# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The Jahresleistungstag, which takes two polls (#108).

The first one asks which location of the year was the best. Its winner gets
an ordinary poll about who is coming, started like any other.
"""

from __future__ import annotations

import logging
import threading
from datetime import date

from telebot.apihelper import ApiTelegramException

from leistungsbot import leistungs_config as lc
from leistungsbot import nomination as rules
from leistungsbot.BotHelper import LeistungsTyp


class JahresHandlers:
    """The Jahresleistungstag, which takes two polls."""

    #: Held while the votes are counted
    counting = threading.Lock()

    def jahres_poll(self, message):
        try:
            if self.refused(message):
                return
            year = self.year_of(message, "/jahrespoll")
            if year is False:
                return
            self.process_jahres_poll(
                message,
                year or rules.default_year(date.today()),
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def process_jahres_poll(self, message, year: int) -> None:
        db = self.helper.db
        running = db.getNomination()
        if running and not running["closed"]:
            self.bot.reply_to(
                message,
                f"Do rennt nu ane fia {running['year']}. "
                "Moch de zerst zua, mit /close_jahrespoll.",
            )
            return

        options = rules.options(
            db.getVisitedInYear(year, int(LeistungsTyp.JAHRES), date.today()),
        )
        if len(options) < rules.MIN_OPTIONS:
            self.bot.reply_to(
                message,
                f"{year} hob i zwenig Lokale fia a Auswoi, "
                f"{rules.MIN_OPTIONS} miassatns scho sei.",
            )
            return

        chat_id = lc.config["leistungschat_id"]
        poll = self.bot.send_poll(
            chat_id,
            f"Wo woas {year} am bestn? Durt gemma zum Jahresleistungstag hi.",
            [rules.label(option["name"]) for option in options],
            allows_multiple_answers=False,
            is_anonymous=True,
        )
        db.addNomination(
            year,
            poll.message_id,
            [option["key"] for option in options],
        )
        self.helper.log_action(message.from_user, "jahrespoll", year=year)
        self.bot.pin_chat_message(chat_id, poll.message_id)
        self.bot.reply_to(
            message,
            "De Wahl rennt! Zuamochn kaunst as mit /close_jahrespoll.",
        )

    def close_jahres_poll(self, message):
        try:
            if self.refused(message):
                return
            # Two at once would both find it open, and the one who comes
            # second gets no votes from telegram to write down.
            with self.counting:
                nomination = self.helper.db.getNomination()
                if nomination is None:
                    self.bot.reply_to(
                        message,
                        "Do gibts nix zum zuamochn. Aufaungen duast mit "
                        "/jahrespoll.",
                    )
                    return
                # Closed already, but the button may have got lost: the votes
                # are in the database, so it can be offered again.
                if not nomination["closed"]:
                    self.count_votes(message, nomination)
                    nomination = self.helper.db.getNomination()
            self.offer_winner(message, nomination)
        except Exception as error:
            self.helper.report_error(message, error)

    def count_votes(self, message, nomination: dict) -> None:
        """! Ends the poll and writes its result down

        Telegram gives the result away only once, in the answer to closing
        the poll, so it is stored before anything else can go wrong.
        """
        chat_id = lc.config["leistungschat_id"]
        try:
            poll = self.bot.stop_poll(chat_id, nomination["poll_id"])
            votes = [option.voter_count for option in poll.options]
        except ApiTelegramException as error:
            # Closed by hand or deleted, which will not get better by trying
            # again. Anything else might.
            if error.error_code != 400:
                raise
            logging.warning("could not read the nomination", exc_info=True)
            votes = None

        self.helper.db.closeNomination(
            nomination["key"],
            votes or [0] * len(nomination["options"]),
        )
        self.helper.log_action(
            message.from_user,
            "close_jahrespoll",
            year=nomination["year"],
        )
        try:
            self.bot.unpin_chat_message(chat_id, nomination["poll_id"])
        except Exception:
            logging.debug("could not unpin the nomination", exc_info=True)

        if votes is None:
            self.bot.reply_to(
                message,
                "De Stimmen kaun i ned auslesn, den Poll hot wer vo Haund "
                "zuagmocht. Schau söwa noch, wer gwunna hot.",
            )
            return
        result = sorted(
            zip(votes, nomination["options"], strict=True),
            key=lambda entry: -entry[0],
        )
        lines = [f"{option['name']}: {count}" for count, option in result]
        self.bot.send_message(
            chat_id,
            f"De Wahl fian Jahresleistungstag {nomination['year']} is "
            "glaufen:\n" + "\n".join(lines),
        )

    def offer_winner(self, message, nomination: dict) -> None:
        most = max(option["votes"] for option in nomination["options"])
        winners = [o for o in nomination["options"] if o["votes"] == most]
        text = "Gleichstand! Wo gemma hi?"
        if len(winners) == 1:
            text = (
                f"Gwunna hot {winners[0]['name']}. Daun brauch ma an Termin."
            )
        self.bot.send_message(
            message.chat.id,
            text,
            reply_markup=self.helper.buttons(
                [(o["name"], {"🍻winner": o["key"]}) for o in winners],
            ),
        )

    def press_winner(self, call, key) -> bool:
        self.start_poller(
            call,
            call.message,
            self.helper.db.getLocationName(key),
            LeistungsTyp.JAHRES,
        )
        return False
