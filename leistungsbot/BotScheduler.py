# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
from __future__ import annotations

import functools
import logging
import re
import threading
import time
from datetime import datetime
from datetime import timedelta

import schedule
import telebot

from leistungsbot import beitrag
from leistungsbot import leistungs_config as lc
from leistungsbot import leistungs_statistik
from leistungsbot import mentions
from leistungsbot import slideshow
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.handlers.fotos import OFFICIAL
from leistungsbot.leistungs_db import LeistungsTagState
from leistungsbot.rows import Leistungstag
from leistungsbot.rows import Location


def job(method):
    """! Marks a method the scheduler runs, and keeps it from ending it

    An exception in a job went straight through `run_pending` and ended the
    thread, and with it every other job until the next restart.
    """

    @functools.wraps(method)
    def survive(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception as error:
            logging.exception("the job %s failed", method.__name__)
            try:
                self.bot.send_message(
                    lc.config["chat_id"],
                    f"Hi Devs!!\nDa Job {method.__name__} is eingangen:\n"
                    f"{error}",
                )
            except Exception:
                logging.exception("could not tell the devs about the job")

    return survive


class Scheduler:
    def __init__(self, bot: telebot.TeleBot, helper) -> None:
        self.bot = bot
        self.helper = helper
        # the helper already holds an open database, no second one needed
        self.db = helper.db
        self.schedule = schedule
        #: told that the thread is alive, see `leistungsbot.health`
        self.on_tick = lambda: None
        self.schedule.every().day.at("12:00").do(self.send_reminder)
        self.schedule.every().monday.at("12:00").do(self.send_reservation)
        self.schedule.every().day.at("19:00").do(self.close_previous)
        self.schedule.every().sunday.at("04:00").do(self.send_backup)
        self.schedule.every().day.at("05:00").do(self.check_locations_monthly)
        self.schedule.every().day.at("10:00").do(self.ask_for_no_shows)
        # while they are all there, and again when one is missing
        self.schedule.every().day.at("21:00").do(self.ask_for_photos, 0)
        self.schedule.every().day.at("12:30").do(self.ask_for_photos, 1)
        self.schedule.every().day.at("18:00").do(self.send_slideshow)
        self.schedule.every().day.at("11:00").do(self.remind_of_fees)
        # late, so that the no-shows are known by then
        self.schedule.every().day.at("17:00").do(self.ask_for_ratings)
        self.start()

    def run_continuously(self, interval=1):
        """Continuously run, while executing pending jobs at each
        elapsed time interval.
        @return cease_continuous_run: threading. Event which can
        be set to cease continuous run. Please note that it is
        *intended behavior that run_continuously() does not run
        missed jobs*. For example, if you've registered a job that
        should run every minute and you set a continuous run
        interval of one hour then your job won't be run 60 times
        at each interval but only once.
        """
        cease_continuous_run = threading.Event()

        class ScheduleThread(threading.Thread):
            @classmethod
            def run(cls):
                while not cease_continuous_run.is_set():
                    self.on_tick()
                    self.schedule.run_pending()
                    time.sleep(interval)

        continuous_thread = ScheduleThread()
        continuous_thread.start()
        return cease_continuous_run

    def start(self):
        # Start the background thread
        self.stop_run_continuously = self.run_continuously()

    def stop(self):
        # Stop the background thread
        self.stop_run_continuously.set()

    @job
    def send_reminder(self, type: LeistungsTyp = None):
        polls = self.db.getOpenLeistungsTag(type) or []
        for poll in polls:
            if (datetime.now() + timedelta(days=2)).date() == poll.date:
                if self.helper.remind(
                    poll,
                    "Reminder. Übermorgen ises so weit, daun is endlich wieder Leistungstag.",
                ):
                    self.helper.log_action(None, "sendreminder", poll.key)

    @job
    def send_reservation(self, type: LeistungsTyp = None):
        polls = self.db.getClosedLeistungsTag(type) or []
        for poll in polls:
            if poll.reserved:
                continue
            if (datetime.now() + timedelta(days=1)).date() == poll.date:
                info = self.db.getLocationInfo(
                    self.db.getLocationName(poll.location),
                )
                self.bot.forward_message(
                    lc.config["leistungsadmin_id"],
                    lc.config["leistungschat_id"],
                    poll.poll_id,
                )
                self.bot.send_message(
                    lc.config["leistungsadmin_id"],
                    self.reservation_text(poll, info),
                    reply_markup=self.helper.reserved_button(poll),
                )

    def reservation_text(
        self,
        leistungstag: Leistungstag,
        info: Location,
    ) -> str:
        """! The nag, with everything needed for the call (#121)

        The phone number stays plain text: telegram makes it something to
        tap on by itself, and does not accept `tel:` links.
        """
        phone = f" ({info.phone})" if info.phone else ""
        text = f"Host eam e scho für moagn schiach reserviert{phone}?"
        people = self.db.getParticipants(leistungstag.key)
        # nobody at all rather means that the votes were not recorded
        if people:
            seats = len(people) + (lc.config.get("reservation_margin") or 0)
            text += f" Tisch für {seats}."
        return f"{text} {info.url}"

    @job
    def close_previous(self, type: LeistungsTyp = None):
        previous = self.db.getLeistungsTags(
            type,
            LeistungsTagState.OPEN,
            before=datetime.now(),
        )
        for prev in previous or []:
            location = self.db.getLocationName(prev.location)
            self.bot.send_message(
                lc.config["leistungsadmin_id"],
                f"Schaut so aus ois ob do a alter Leistungstag nuned geclosed worden is...I schlias {location} fia eich.",
            )
            self.db.closeLeistungstag(prev.key)
            self.helper.log_action(
                None,
                "closepoll",
                prev.key,
                location=location,
            )
            self.bot.stop_poll(
                lc.config["leistungschat_id"],
                prev.poll_id,
            )

    @job
    def send_backup(self) -> None:
        """! Posts a copy of the database into the backup chat

        Does nothing when no `backupchat_id` is configured, so an existing
        deployment does not start posting its database somewhere by accident.
        """
        chat_id = lc.config.get("backupchat_id")
        if not chat_id:
            logging.debug("no backupchat_id configured, skipping the backup")
            return
        self.helper.send_backup(chat_id)
        self.helper.log_action(None, "backup")

    def yesterdays(self) -> list[Leistungstag]:
        """! The leistungstage whose votes are known, from yesterday"""
        yesterday = (datetime.now() - timedelta(days=1)).date()
        return [
            leistungstag
            for leistungstag in self.db.getLeistungstageByDate(yesterday) or []
            if leistungstag.telegram_poll_id
        ]

    @job
    def ask_for_no_shows(self) -> None:
        """! Lets the admins correct who was there (#122)"""
        for leistungstag in self.yesterdays():
            if self.db.getParticipants(leistungstag.key):
                self.helper.ask_who_came(
                    lc.config["leistungsadmin_id"],
                    leistungstag,
                )

    @job
    def ask_for_ratings(self) -> None:
        """! Asks everybody who was there what the location was worth (#73)

        In private, which telegram only allows with people who have written
        to the bot before. The others get one message in the group, with a
        link that opens that chat and starts the rating.
        """
        for leistungstag in self.yesterdays():
            name = self.db.getLocationName(leistungstag.location)
            unreachable = []
            for member in self.db.getUnrated(leistungstag):
                try:
                    self.bot.send_message(
                        member["user_id"],
                        f"Wia woas gestern in {name}?",
                        reply_markup=self.helper.buttons(
                            [("🌕 Bewerten", {"🍻rate": leistungstag.key})],
                        ),
                    )
                except Exception:
                    # usually somebody who never wrote to the bot, and it
                    # must not cost the others their question
                    logging.info(
                        "could not ask member %s in private",
                        member["key"],
                        exc_info=True,
                    )
                    unreachable.append(member)
            if unreachable:
                self.ask_in_the_group(leistungstag, unreachable)

    def ask_in_the_group(
        self,
        leistungstag: Leistungstag,
        members: list,
    ) -> None:
        markup = telebot.types.InlineKeyboardMarkup()
        markup.add(
            telebot.types.InlineKeyboardButton(
                "🌕 Bewerten",
                url=f"https://t.me/{self.bot.get_me().username}"
                f"?start=rate_{leistungstag.key}",
            ),
        )
        self.bot.send_message(
            lc.config["leistungschat_id"],
            f"Wia woas gestern? {mentions.mentions(members)}, "
            "gebts da Location a boa Monde!",
            reply_markup=markup,
            parse_mode=mentions.PARSE_MODE,
        )

    @job
    def ask_for_photos(self, days_ago: int) -> None:
        """! Asks the admins for the photos that are missing (#125)"""
        day = (datetime.now() - timedelta(days=days_ago)).date()
        for leistungstag in self.db.getLeistungstageByDate(day) or []:
            there = {
                photo["kind"] for photo in self.db.getPhotos(leistungstag.key)
            }
            missing = [
                name for kind, name in OFFICIAL.items() if kind not in there
            ]
            if missing:
                self.bot.send_message(
                    lc.config["leistungsadmin_id"],
                    f"📷 Fian {self.helper.title_of(leistungstag)} brauch i "
                    f"nu: {' und '.join(missing)}. Schickts ma's ois Antwort "
                    "auf de Nachricht, oda privat.",
                )

    @job
    def send_slideshow(self) -> None:
        """! Looks back at the year, on the day the configuration names"""
        today = datetime.now()
        day = re.fullmatch(
            r"([0-9]{1,2})\.([0-9]{1,2})\.?",
            str(lc.config.get("slideshow_day") or ""),
        )
        if not day or (int(day[1]), int(day[2])) != (today.day, today.month):
            return
        year = slideshow.default_year(today.date())
        if leistungs_statistik.visits(self.db, year, today.date()):
            # minutes of downloading and rendering, and the watchdog waits for
            # this thread
            threading.Thread(
                target=self.make_slideshow,
                args=(year,),
                name="slideshow",
                daemon=True,
            ).start()

    @job
    def make_slideshow(self, year: int) -> None:
        with slideshow.MAKING:
            self.helper.send_slideshow(lc.config["leistungschat_id"], year)

    @job
    def remind_of_fees(self) -> None:
        """! Tells everybody who owes their membership fee, in private

        On the first of a month, and not at new year: nobody can be late
        with a fee on the day it is due.
        """
        today = datetime.now()
        fee = beitrag.fee()
        if (
            not lc.config.get("fee_reminder")
            or fee is None
            or today.day != 1
            or today.month == 1
        ):
            return
        paid = self.db.getPaid(today.year)
        for member in self.db.getMembers():
            missing = fee - paid.get(member["key"], 0)
            if missing <= 0:
                continue
            try:
                self.bot.send_message(
                    member["user_id"],
                    f"Da Kassier wort nu auf {beitrag.euros(missing)} "
                    f"Mitgliedsbeitrag fia {today.year}.",
                )
            except Exception:
                # usually somebody who never wrote to the bot
                logging.info(
                    "could not remind member %s of the fee",
                    member["key"],
                    exc_info=True,
                )

    @job
    def check_locations_monthly(self) -> None:
        # `schedule` counts days and weeks, not months
        if datetime.now().day == 1:
            self.check_locations()

    def check_locations(self) -> None:
        """! Finds out which locations went out of business (#120)

        Nothing is concluded from an error or from a place google says
        nothing about. Visited ones are asked about as well, so that the
        anniversary does not end in front of a locked door.
        """
        gone = []
        back = []
        for location in self.db.getLocations():
            # as many requests as there are locations, so not all at once
            time.sleep(0.5)
            self.on_tick()
            try:
                status = self.helper.google.getBusinessStatus(
                    location.place_id,
                )
            except Exception:
                logging.warning(
                    "could not check %s",
                    location.name,
                    exc_info=True,
                )
                continue
            if status == "CLOSED_PERMANENTLY" and not location.closed_down:
                self.db.setLocationClosedDown(location.key, True)
                gone.append(location.name)
            elif status == "OPERATIONAL" and location.closed_down:
                self.db.setLocationClosedDown(location.key, False)
                back.append(location.name)

        lines = []
        if gone:
            lines.append("Für immer zuagsperrt: " + ", ".join(gone))
        if back:
            lines.append("Wieder offn: " + ", ".join(back))
        if lines:
            self.bot.send_message(
                lc.config["leistungsadmin_id"],
                "\n".join(lines),
            )


if __name__ == "__main__":
    from leistungsbot.BotHelper import Helper

    bot = telebot.TeleBot(lc.config["bot_token"])
    s = Scheduler(bot, Helper(bot))
    s.start()
