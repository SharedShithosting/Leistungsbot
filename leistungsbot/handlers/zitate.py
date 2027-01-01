# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The lines of the evening."""

from __future__ import annotations

from datetime import datetime

from leistungsbot import leistungs_config as lc

#: How long a line can be and still be one
MAX_LENGTH = 500


class ZitatHandlers:
    """The lines of the evening."""

    def not_for_here(self, message) -> bool:
        """! Whether something of the group would leave it, and says so

        It may be looked at in the leistungschat, and by its people in
        private.
        """
        if str(message.chat.id) == str(lc.config["leistungschat_id"]):
            return False
        if message.chat.type != "private":
            self.bot.reply_to(
                message,
                "Des geht nur im Leistungschat, oda privat.",
            )
            return True
        return self.is_a_stranger(message.from_user, message.chat.id)

    def zitat(self, message):
        try:
            if self.not_for_here(message):
                return
            if message.reply_to_message:
                self.save_quote(message, message.reply_to_message)
                return
            quote = self.helper.db.getRandomQuote()
            if quote is None:
                self.bot.reply_to(
                    message,
                    "I hob nu kane Zitate. Antwort mit /zitat auf a "
                    "Nachricht, daun merk i mas.",
                )
                return
            self.bot.send_message(
                message.chat.id,
                f"„{quote['text']}“\n{quote['name']}, "
                f"{quote['said'].strftime(self.helper.dateformat)}",
                reply_markup=self.forget_button(quote["key"]),
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def forget_button(self, key: int):
        return self.helper.buttons([("🗑 Vergiss des", {"🍻unquote": key})])

    def why_not(self, message, original) -> str | None:
        """! What keeps a message from being a quote"""
        if str(message.chat.id) != str(lc.config["leistungschat_id"]):
            return "Zitiert wird nur, wos im Leistungschat gsogt wird."
        if original.forward_origin:
            return "Des is weitergleitet. Antwort aufs Original."
        if original.from_user.is_bot and not original.sender_chat:
            return "Bots sogn nix Zitierwürdiges."
        if not original.text:
            return "Nur Text kau ma zitiern."
        if len(original.text) > MAX_LENGTH:
            return f"Des is z'lang, mehr ois {MAX_LENGTH} Zeichen lest kana."
        return None

    def save_quote(self, message, original) -> None:
        reason = self.why_not(message, original)
        if reason:
            self.bot.reply_to(message, reason)
            return
        # an anonymous admin or a channel, telegram puts a bot in `from` then
        group = original.sender_chat
        key = self.helper.db.addQuote(
            None if group else original.from_user.id,
            group.title if group else original.from_user.full_name,
            original.text,
            original.message_id,
            datetime.fromtimestamp(original.date),
            message.from_user.id,
        )
        if key is None:
            self.bot.reply_to(message, "Des hob i ma scho gmerkt.")
            return
        self.bot.reply_to(
            message,
            "Is gmerkt! 📝",
            reply_markup=self.forget_button(key),
        )

    def press_unquote(self, call, key) -> bool:
        quote = self.helper.db.getQuote(key)
        if quote:
            if quote[
                "user_id"
            ] != call.from_user.id and not self.helper.user_has_permission(
                call.from_user.id
            ):
                self.bot.reply_to(
                    call.message,
                    "Nur wer des gsogt hot, und de Admins.",
                )
                return True
            self.helper.db.removeQuote(key)
        # the quote may be in this message, so it is not just the button
        with self.helper.unchanged_is_fine():
            self.bot.edit_message_text(
                "Des Zitat is vergessn.",
                call.message.chat.id,
                call.message.message_id,
            )
        return True

    def zitate(self, message):
        try:
            if self.not_for_here(message):
                return
            number = self.number_of(message, "/zitate")
            if number is None:
                return
            leistungstag = self.helper.db.getLeistungstagByNumber(number)
            if leistungstag is None:
                self.bot.reply_to(message, "Den Leistungstag gibts ned.")
                return
            quotes = self.helper.db.getQuotes(leistungstag["key"])
            if not quotes:
                self.bot.reply_to(message, "Do hot kana nix Gscheits gsogt.")
                return
            name = self.helper.db.getLocationName(leistungstag["location"])
            self.helper.send_lines(
                message.chat.id,
                [f"Leistungstag {number}, {name}", ""]
                + [f"„{q['text']}“ ({q['name']})" for q in quotes],
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def number_of(self, message, command: str) -> int | None:
        """! The leistungstag behind a command, or `None` and an answer"""
        arguments = message.text.split()[1:]
        if (
            len(arguments) == 1
            and arguments[0].isdecimal()
            and len(arguments[0]) < 7
        ):
            return int(arguments[0])
        self.bot.reply_to(
            message,
            f"Mit da Nummer vom Leistungstag, zum Beispü {command} 12",
        )
        return None
