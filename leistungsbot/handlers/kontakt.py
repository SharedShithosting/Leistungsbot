# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Messages from outside, for instance from the website, to the admins.

The website is static: it cannot keep a secret, so neither a bot token nor a
webhook key may be on it. It links to `t.me/<bot>?start=kontakt` instead, and
the visitor writes to the bot.
"""

from __future__ import annotations

from datetime import datetime
from datetime import timedelta

from leistungsbot import leistungs_config as lc
from leistungsbot import mentions
from leistungsbot.states import LeistungsState

#: How many messages one person gets through to the admins in `WINDOW`
LIMIT = 3
WINDOW = timedelta(hours=1)


class KontaktHandlers:
    def kontakt(self, message):
        try:
            if message.chat.type != "private":
                self.bot.reply_to(
                    message,
                    "Des geht nur privat, schreib mir direkt.",
                )
                return
            self.start_contact(message)
        except Exception as error:
            self.helper.report_error(message, error)

    def contact_from_link(self, message) -> bool:
        """! Handles the `/start kontakt` the website leads to"""
        if (
            message.chat.type != "private"
            or message.text.strip() != "/start kontakt"
        ):
            return False
        self.start_contact(message)
        return True

    def start_contact(self, message) -> None:
        if self.wrote_too_often(message):
            return
        self.bot.send_message(
            message.chat.id,
            "Servas! Schreib mir in ana Nachricht, wos d' uns sogn wüst, und "
            "i gibs an de Admins weiter. Sie sehn a dein Telegram-Namen, "
            "damit s' da antworten kennan. Mit /cancel losst as bleibn.",
        )
        self.bot.set_state(
            message.from_user.id,
            LeistungsState.contactMessage,
            message.chat.id,
        )

    def contact_message(self, message):
        try:
            if self.wrote_too_often(message):
                return
            admins = lc.config["leistungsadmin_id"]
            forwarded = self.bot.forward_message(
                admins,
                message.chat.id,
                message.message_id,
            )
            # right away: whatever fails below, the admins have it
            self.context_of(message).contacted.append(datetime.now())
            self.bot.delete_state(message.from_user.id, message.chat.id)
            # A forwarded message does not link to everybody: who it came
            # from is up to their privacy settings.
            sender = mentions.mention(
                {
                    "user_id": message.from_user.id,
                    "name": message.from_user.full_name,
                },
            )
            username = message.from_user.username
            handle = f"@{username}" if username else message.from_user.id
            self.bot.send_message(
                admins,
                f"☝️ A Nachricht an eich von {sender} ({handle}). "
                "Bitte privat schreiben, a Antwort do herin kummt ned an.",
                parse_mode=mentions.PARSE_MODE,
                reply_to_message_id=forwarded.message_id,
            )
            self.bot.send_message(
                message.chat.id,
                "Danke, dei Nachricht is bei de Admins!",
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def contact_without_text(self, message):
        try:
            self.bot.send_message(
                message.chat.id,
                "I kann nur an Text weitergeben. Schreib ma des bitte, "
                "oder losses mit /cancel bleibn.",
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def wrote_too_often(self, message) -> bool:
        """! Whether somebody has to wait, and tells them"""
        context = self.context_of(message)
        since = datetime.now() - WINDOW
        context.contacted = [at for at in context.contacted if at > since]
        if len(context.contacted) < LIMIT:
            return False
        self.bot.delete_state(message.from_user.id, message.chat.id)
        self.bot.send_message(
            message.chat.id,
            "De Admins hom scho a poa Nachrichten vo dir. "
            "Loss eana a bissl Zeit und probiers in ana Stund nu amoi.",
        )
        return True
