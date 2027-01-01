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
from leistungsbot.rows import Leistungstag

#: How long a line can be and still be one
MAX_LENGTH = 500


class ZitatHandlers:
    """The lines of the evening."""

    def zitat(self, message):
        try:
            if self.not_for_here(message, message.from_user):
                return
            original = self.answered(message)
            if original:
                self.save_quote(message, original)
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
                call.from_user.id,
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
            if self.not_for_here(message, message.from_user):
                return
            number = self.number_of(message, "/zitate")
            if number is None:
                return
            leistungstag = self.helper.db.getLeistungstagByNumber(number)
            if leistungstag is None:
                self.bot.reply_to(message, "Den Leistungstag gibts ned.")
                return
            self.send_quotes(message.chat.id, leistungstag)
        except Exception as error:
            self.helper.report_error(message, error)

    def press_quotes(self, call, key) -> bool:
        """! The button in the history, which also has those without number"""
        if not self.not_for_here(call.message, call.from_user):
            leistungstag = self.helper.db.getLeistungstag(key)
            if leistungstag:
                self.send_quotes(call.message.chat.id, leistungstag)
        return True

    def send_quotes(self, chat_id, leistungstag: Leistungstag) -> None:
        quotes = self.helper.db.getQuotes(leistungstag.key)
        if not quotes:
            self.bot.send_message(chat_id, "Do hot kana nix Gscheits gsogt.")
            return
        self.helper.send_lines(
            chat_id,
            [self.helper.title_of(leistungstag), ""]
            + [f"„{quote['text']}“ ({quote['name']})" for quote in quotes],
        )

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
