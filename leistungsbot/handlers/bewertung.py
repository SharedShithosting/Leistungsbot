# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Rating a location: one message, one row of buttons per criterion."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date
from datetime import datetime

from telebot.types import InlineKeyboardButton
from telebot.types import InlineKeyboardMarkup

from leistungsbot import kriterien
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.rows import Leistungstag


class BewertungHandlers:
    def rate_location_handler(self, message):
        try:
            if message.chat.type != "private":
                self.helper.bot.reply_to(
                    message,
                    "Und wenn ma des ned im Gruppenchat machen, du Bauernschädl?",
                )
                return
            latest = self.helper.db.getLeistungsTags(
                LeistungsTyp.NORMAL,
                max_results=1,
                before=datetime.now(),
            )
            if not latest:
                self.bot.reply_to(message, "Do woa nu kan Leistungstag.")
                return
            self.start_rating(message, message.chat.id, latest[0])
        except Exception as error:
            self.helper.report_error(message, error)

    def rate_from_link(self, message) -> bool:
        """! Handles the `/start rate_12` a link in the group leads to

        @returns Whether it was one, and there is something to rate
        """
        link = re.fullmatch(r"/start rate_([0-9]{1,9})", message.text.strip())
        if not link or message.chat.type != "private":
            return False
        return self.ask_for_rating(message, message.chat, int(link[1]))

    def press_rate(self, call, key) -> bool:
        if call.message.chat.type == "private":
            self.ask_for_rating(call, call.message.chat, key)
        return False

    def ask_for_rating(self, update, chat, key: int) -> bool:
        """! Asks the same as /rate_location

        @param update The message or button press that asked for it
        @returns Whether there is such a leistungstag in the past
        """
        leistungstag = self.helper.db.getLeistungstag(key)
        if leistungstag is None or leistungstag.date > date.today():
            return False
        self.start_rating(update, chat.id, leistungstag)
        return True

    def start_rating(self, update, chat_id, leistungstag) -> None:
        self.helper.send_location_info2(chat_id, leistungstag.location)
        # what was pressed on an earlier message does not show on this one
        self.context_of(update).ratings.pop(leistungstag.key, None)
        text, markup = self.rating_form(leistungstag.key, {})
        self.bot.send_message(chat_id, text, reply_markup=markup)

    def rating_form(self, key: int, given: dict[str, int]):
        """! The text and the buttons, with what was given so far"""
        lines = ["Wiafü Monde wüst erm geben? Auslossn geht a.", ""]
        markup = InlineKeyboardMarkup(row_width=1 + kriterien.BEST)
        for index, name in enumerate(kriterien.criteria()):
            moons = given.get(name)
            shown = self.helper.get_stars(moons) if moons else "–"
            lines.append(f"{name}: {shown}")

            # the name is a button as well, and takes the moons away
            markup.row(
                self.star_button(name, key, index, 0),
                *(
                    self.star_button(
                        f"✓ {n}" if n == moons else str(n),
                        key,
                        index,
                        n,
                    )
                    for n in range(1, kriterien.BEST + 1)
                ),
            )
        markup.row(
            InlineKeyboardButton(
                "✅ Fertig",
                callback_data=json.dumps({"🍻rated": key}),
            ),
        )
        return "\n".join(lines), markup

    def star_button(self, label: str, *value: int) -> InlineKeyboardButton:
        """! @param value Leistungstag, index of the criterion, moons"""
        return InlineKeyboardButton(
            label,
            callback_data=json.dumps({"🍻stars": value}),
        )

    def press_stars(self, call, val) -> bool:
        """! @returns Always that the keyboard stays"""
        names = kriterien.criteria()
        if (
            not isinstance(val, list)
            or len(val) != 3
            or not all(type(number) is int for number in val)
            or not 0 <= val[1] < len(names)
            or not 0 <= val[2] <= kriterien.BEST
        ):
            return True
        key, index, count = val
        context = self.context_of(call)
        with context.rating:
            given = context.ratings.setdefault(key, {})
            # the same number again takes it back
            if count == 0 or given.get(names[index]) == count:
                given.pop(names[index], None)
            else:
                given[names[index]] = count
            self.show_rating(call, key, given)
        return True

    def show_rating(self, call, key: int, given: dict[str, int]) -> None:
        text, markup = self.rating_form(key, given)
        with self.helper.unchanged_is_fine():
            self.bot.edit_message_text(
                text,
                call.message.chat.id,
                call.message.message_id,
                reply_markup=markup,
            )

    def press_rated(self, call, key) -> bool:
        db = self.helper.db
        chat_id = call.message.chat.id
        if self.is_a_stranger(call.from_user, chat_id):
            return False
        leistungstag = db.getLeistungstag(key)
        if leistungstag is None or leistungstag.date > date.today():
            self.bot.send_message(chat_id, "Den Leistungstag gibts nimma.")
            return False
        context = self.context_of(call)
        # until it is saved, or a second tap would find nothing at all
        with context.rating:
            given = context.ratings.pop(key, None)
            if given:
                answer = self.save_rating(call.from_user, leistungstag, given)
            elif db.hasRated(leistungstag.location, call.from_user.id):
                answer = "Du host eh scho obgstimmt."
            else:
                # after a restart the message may still show some
                self.show_rating(call, key, {})
                self.bot.send_message(chat_id, "Ans braucht i scho.")
                return True
        self.bot.send_message(chat_id, answer)
        return False

    def save_rating(
        self,
        user,
        leistungstag: Leistungstag,
        given: dict,
    ) -> str:
        """! @returns What to tell them"""
        db = self.helper.db
        db.rememberMember(user.id, user.full_name)
        try:
            db.rateByCriteria(leistungstag.location, user.id, given)
        except sqlite3.IntegrityError:
            return "WAHLBETRUG!! Du host schomoi obgstimmt."
        return "Danke, dei Bewertung is gspeichert!"
