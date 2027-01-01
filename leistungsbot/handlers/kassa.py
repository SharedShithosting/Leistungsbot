# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The membership fees, for the Kassier and for everybody who owes one."""

from __future__ import annotations

import re
from datetime import date

from leistungsbot import beitrag
from leistungsbot import leistungs_config as lc
from leistungsbot.verein import Role

KASSIERE = (Role.KASSIER, Role.KASSIER_STV)
YEAR = re.compile("20[0-9]{2}")


class KassaHandlers:
    def may_handle_money(self, user_id: int) -> bool:
        """! Whether somebody is the Kassier, or an admin"""
        db = self.helper.db
        member = db.getUserKey(user_id)
        if any(member in db.getRoleHolders(role) for role in KASSIERE):
            return True
        return self.helper.user_has_permission(user_id)

    def no_kassa(self, message) -> bool:
        """! Whether there is nothing to do here, and says why"""
        answer = None
        if not self.may_handle_money(message.from_user.id):
            answer = "Diese Funktion ist nicht für den Pöbel gedacht."
        elif beitrag.fee() is None:
            answer = self.NO_FEE
        if answer:
            self.bot.reply_to(message, answer)
        return bool(answer)

    NO_FEE = (
        "Es is ka Beitrag eingstellt. Der ghört ois membership_fee in de "
        "Konfiguration."
    )

    def is_confidential(self, chat) -> bool:
        return chat.type == "private" or str(chat.id) == str(
            lc.config["leistungsadmin_id"],
        )

    def everybody_reads_along(self, message) -> bool:
        """! Who owes what is not for every chat, and says so"""
        if self.is_confidential(message.chat):
            return False
        self.bot.reply_to(
            message,
            "Wer wos schuldig is, geht ned olle wos au. "
            "Schreib mir privat, oda in da Admin-Gruppn.",
        )
        return True

    # ─────────────────────────────── recording ──────────────────────────────

    def bezahlt(self, message):
        """! /bezahlt [year] [name] [amount], in any order

        As a reply it is about the author of that message, unless there is a
        name.
        """
        try:
            if self.no_kassa(message):
                return
            year, amount, name = date.today().year, None, []
            for argument in message.text.split()[1:]:
                cents = beitrag.to_cents(argument)
                if YEAR.fullmatch(argument):
                    year = int(argument)
                elif cents:
                    amount = cents
                elif argument != "€":
                    name.append(argument)

            original = self.answered(message)
            if original and not name:
                author = original.from_user
                member = self.helper.db.getUserKey(author.id)
                if member is None:
                    self.bot.reply_to(
                        message,
                        f"{author.full_name} is ka Mitglied. "
                        "Des geht mit /mitglied.",
                    )
                    return
                self.record_payment(
                    message,
                    message.chat,
                    member,
                    amount,
                    year,
                )
                return
            if self.everybody_reads_along(message):
                return
            self.ask_who_paid(
                message,
                year,
                amount,
                " ".join(name).removeprefix("@"),
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def ask_who_paid(self, message, year, amount, name: str) -> None:
        owing = [
            (member, cents)
            for member, cents in self.owing(year)
            if name.casefold() in member["name"].casefold()
        ]
        if not owing:
            self.bot.reply_to(
                message,
                (
                    f"Do find i neamd, der fia {year} nu wos schuldig is."
                    if name
                    else f"Fia {year} hom olle zoiht!"
                ),
            )
            return
        self.bot.send_message(
            message.chat.id,
            f"Wer hot {beitrag.euros(amount) if amount else 'den Beitrag'} "
            f"fia {year} zoiht?",
            reply_markup=self.helper.buttons(
                [
                    (
                        member["name"],
                        {"🍻paid": [member["key"], amount or 0, year]},
                    )
                    for member, _ in owing
                ],
            ),
        )

    def owing(self, year: int) -> list[tuple[dict, int]]:
        """! The members who have not paid everything, and what is missing"""
        paid = self.helper.db.getPaid(year)
        fee = beitrag.fee()
        return [
            (member, fee - paid.get(member["key"], 0))
            for member in self.helper.db.getMembers()
            if paid.get(member["key"], 0) < fee
        ]

    def press_paid(self, call, val) -> bool:
        if not self.presser_handles_money(call):
            return True
        member, amount, year = val
        self.record_payment(
            call,
            call.message.chat,
            member,
            amount or None,
            year,
        )
        return False

    def presser_handles_money(self, call) -> bool:
        if beitrag.fee() and self.may_handle_money(call.from_user.id):
            return True
        self.bot.reply_to(
            call.message,
            "Diese Funktion ist nicht für den Pöbel gedacht.",
        )
        return False

    def record_payment(self, update, chat, key, amount, year) -> None:
        """! @param amount In cents, `None` for what is still missing"""
        db = self.helper.db
        member = db.getMember(key)
        name = member["name"] or f"#{member['user_id']}"
        if member["left"]:
            self.bot.send_message(chat.id, f"{name} is nimma dabei.")
            return
        fee = beitrag.fee()
        amount = amount or fee - db.getPaid(year).get(key, 0)
        # only a button press has one, and it is the message of the button
        pressed = getattr(update, "message", None)
        button = f"{chat.id}:{pressed.message_id}:{key}" if pressed else None
        payment = (
            db.addPayment(key, year, amount, update.from_user.id, fee, button)
            if amount > 0
            else None
        )
        if payment is None:
            self.bot.send_message(
                chat.id,
                (
                    f"{name} hot fia {year} scho zoiht."
                    if db.getPaid(year).get(key, 0) >= fee
                    else f"De Zahlung von {name} hob i scho aufgschriebn."
                ),
            )
            return
        self.helper.log_action(
            update.from_user,
            "bezahlt",
            member=name,
            year=year,
            amount=beitrag.euros(amount),
        )
        text = f"{name} hot {beitrag.euros(amount)} fia {year} zoiht, danke!"
        missing = fee - db.getPaid(year)[key]
        if not self.is_confidential(chat):
            text = f"{name} hot zoiht, danke!"
        elif missing > 0:
            text += f" {beitrag.euros(missing)} fehln nu."
        self.bot.send_message(
            chat.id,
            text,
            reply_markup=self.helper.buttons(
                [("↩️ Des woa a Irrtum", {"🍻unpaid": payment})],
            ),
        )

    def press_unpaid(self, call, key) -> bool:
        if not self.presser_handles_money(call):
            return True
        db = self.helper.db
        payment = db.getPayment(key)
        if payment is None or not db.removePayment(key):
            self.bot.send_message(
                call.message.chat.id,
                "De Zahlung gibts nimma.",
            )
            return False
        name = db.getMember(payment["member"])["name"]
        amount = beitrag.euros(payment["amount"])
        self.helper.log_action(
            call.from_user,
            "bezahlt",
            member=name,
            year=payment["period"],
            amount=amount,
            taken_back=True,
        )
        self.bot.send_message(
            call.message.chat.id,
            (
                f"De {amount} von {name} san zruckgnumma."
                if self.is_confidential(call.message.chat)
                else f"De Zahlung von {name} is zruckgnumma."
            ),
        )
        return False

    # ──────────────────────────────── looking ───────────────────────────────

    def kassa(self, message):
        try:
            if self.no_kassa(message) or self.everybody_reads_along(message):
                return
            year = self.year_of(message, "/kassa")
            if year is False:
                return
            year = year or date.today().year
            db = self.helper.db
            paid = db.getPaid(year)
            owing = self.owing(year)
            # somebody who left after paying has paid nevertheless
            settled = [
                member["name"]
                for member in db.getMembers() + db.getMembers(left=True)
                if paid.get(member["key"], 0) >= beitrag.fee()
            ]
            lines = [
                f"💰 Kassa {year}",
                f"Beitrag: {beitrag.euros(beitrag.fee())}",
                f"Eingnumma: {beitrag.euros(sum(paid.values()))}",
                "",
                f"Zoiht ({len(settled)}):",
                *settled,
                "",
                f"Offen ({len(owing)}):",
                *(f"{m['name']}, {beitrag.euros(c)}" for m, c in owing),
            ]
            self.helper.send_lines(message.chat.id, lines)
        except Exception as error:
            self.helper.report_error(message, error)

    def meinbeitrag(self, message):
        try:
            if self.everybody_reads_along(message):
                return
            db = self.helper.db
            key = db.getUserKey(message.from_user.id)
            year = date.today().year
            fee = beitrag.fee()
            if fee is None:
                answer = "Es gibt ka Beitrag, den i kenn."
            elif key is None or db.getMember(key)["left"]:
                answer = "Du bist ka Mitglied, du bist ma nix schuldig."
            else:
                missing = fee - db.getPaid(year).get(key, 0)
                answer = (
                    f"Fia {year} san nu {beitrag.euros(missing)} offen. "
                    "Zoin kannst beim Kassier."
                    if missing > 0
                    else f"Fia {year} is ois zoiht, danke!"
                )
            self.bot.reply_to(message, answer)
        except Exception as error:
            self.helper.report_error(message, error)
