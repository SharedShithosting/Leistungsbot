# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Maintenance commands, for whoever runs the bot."""

from __future__ import annotations

import io
import logging

from leistungsbot import leistungs_config as lc
from leistungsbot import log_capture

logger = logging.getLogger(__name__)


class AdminHandlers:
    """Maintenance commands, for whoever runs the bot."""

    def showIds(self, message):
        try:
            if message.from_user.username in lc.config["usernames"]:
                groups = self.group_registry.groups()
                lines = [
                    f"{chat_id} {title}\n"
                    for chat_id, title in sorted(groups.items())
                ]
                content = "".join(lines) or "No group chats recorded yet.\n"
                logger.info("Sending list of %d groups to owner", len(groups))
                self.bot.send_document(
                    message.chat.id,
                    io.BytesIO(content.encode("utf-8")),
                    timeout=60,
                    visible_file_name="joined_groups.txt",
                )
            else:
                self.bot.reply_to(
                    message,
                    f"Sorry {message.from_user.username}! You Are Not Allowed To Use This Command,",
                )
        except Exception as error:
            self.helper.report_error(message, error)

    def stats(self, message):
        try:
            if message.from_user.username in lc.config["usernames"]:
                poll_count = self.helper.db.getHistoryCount()
                group_count = len(self.group_registry.groups())
                logger.info("Sending stats to owner")
                self.bot.reply_to(
                    message,
                    f"Number of polls Made: {poll_count}\n"
                    f"#Nr of groups bot has been added to: {group_count}",
                )
            else:
                self.bot.reply_to(
                    message,
                    f"Sorry {message.from_user.username}! You Are Not Allowed To Use This Command,",
                )
        except Exception as error:
            self.helper.report_error(message, error)

    def ViewTheLogsFile(self, message):
        try:
            if message.from_user.username in lc.config["usernames"]:
                content = log_capture.read_logs()
                logger.info("Owner asked for the logs")
                if not content.strip():
                    self.bot.reply_to(
                        message,
                        "No log entries have been recorded yet.",
                    )
                    return
                self.bot.send_document(
                    message.chat.id,
                    io.BytesIO(content.encode("utf-8")),
                    timeout=60,
                    disable_notification=True,
                    visible_file_name="leistungsbot.log",
                )
            else:
                self.bot.reply_to(
                    message,
                    f"Sorry {message.from_user.username}! You Are Not Allowed For This Command.",
                )
        except Exception as error:
            self.bot.reply_to(message, f"Error: {error}")

    def backup(self, message):
        try:
            if not self.helper.sender_has_permission(message):
                self.bot.reply_to(
                    message,
                    "Diese Funktion ist nicht für den Pöbel gedacht.",
                )
                return

            self.bot.reply_to(message, "I grab da de Datenbank zaum ...")
            self.helper.send_backup(message.chat.id)
            self.helper.log_action(message.from_user, "backup")
        except Exception as error:
            self.helper.report_error(message, error)
