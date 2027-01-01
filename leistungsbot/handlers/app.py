# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Where to find the mini app, see `leistungsbot.web`."""

from __future__ import annotations

import logging

import telebot
from telebot.types import InlineKeyboardButton
from telebot.types import InlineKeyboardMarkup

from leistungsbot import leistungs_config as lc
from leistungsbot.web import app as web


class AppHandlers:
    def app(self, message):
        try:
            self.offer_app(message)
        except Exception as error:
            self.helper.report_error(message, error)

    def app_from_link(self, message) -> bool:
        """! Handles the `/start app` a button in a group leads to"""
        if message.chat.type != "private" or message.text != "/start app":
            return False
        self.offer_app(message)
        return True

    def offer_app(self, message) -> None:
        url = lc.config.get("webapp_url")
        if not url:
            self.bot.reply_to(message, "Do is ka App eingricht.")
            return
        # telegram only lets a button open it in a private chat
        target = (
            {"web_app": telebot.types.WebAppInfo(url)}
            if message.chat.type == "private"
            else {
                "url": f"https://t.me/{self.bot.get_me().username}?start=app",
            }
        )
        markup = InlineKeyboardMarkup()
        markup.add(InlineKeyboardButton("🍻 Aufmochn", **target))
        self.bot.send_message(
            message.chat.id,
            "Termine, Locations, Statistik, und fia Admins ois zum Druckn:",
            reply_markup=markup,
        )

    def start_web(self) -> None:
        """! Serves the mini app and puts it on the menu button

        Never raises: without it the bot is still a working bot.
        """
        try:
            if not web.start(self):
                return
            self.bot.set_chat_menu_button(
                menu_button=telebot.types.MenuButtonWebApp(
                    "web_app",
                    "App",
                    telebot.types.WebAppInfo(lc.config["webapp_url"]),
                ),
            )
        except Exception:
            logging.exception("could not start the web pages")
