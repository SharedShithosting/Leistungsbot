# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
from __future__ import annotations

import functools
import logging
import threading
import time
from datetime import datetime
from datetime import timedelta

import schedule
import telebot

from leistungsbot import leistungs_config as lc
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.leistungs_db import LeistungsTagState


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
                    f"Hi Devs!!\nDa Job {method.__name__} is eingangen:\n" f"{error}",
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
        polls = self.db.getOpenLeistungsTag(type)
        for poll in polls:
            if (datetime.now() + timedelta(days=2)).date() == poll["date"]:
                self.bot.send_message(
                    lc.config["leistungschat_id"],
                    "Reminder. Übermorgen ises so weit, daun is endlich wieder Leistungstag.",
                    reply_to_message_id=poll["poll_id"],
                )

    @job
    def send_reservation(self, type: LeistungsTyp = None):
        polls = self.db.getClosedLeistungsTag(type)
        for poll in polls:
            if (datetime.now() + timedelta(days=1)).date() == poll["date"]:
                info = self.db.getLocationInfo(
                    self.db.getLocationName(poll["location"]),
                )
                self.bot.forward_message(
                    lc.config["leistungsadmin_id"],
                    lc.config["leistungschat_id"],
                    poll["poll_id"],
                )
                self.bot.send_message(
                    lc.config["leistungsadmin_id"],
                    f'Host eam e scho für moagn schiach reserviert ({info["phone"]})? {info["url"]}',
                )

    @job
    def close_previous(self, type: LeistungsTyp = None):
        previous = self.db.getLeistungsTags(
            type,
            LeistungsTagState.OPEN,
            before=datetime.now(),
        )
        for prev in previous:
            location = self.db.getLocationName(prev["location"])
            self.bot.send_message(
                lc.config["leistungsadmin_id"],
                f"Schaut so aus ois ob do a alter Leistungstag nuned geclosed worden is...I schlias {location} fia eich.",
            )
            self.db.closeLeistungstag(prev["key"])
            self.bot.stop_poll(
                lc.config["leistungschat_id"],
                prev["poll_id"],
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
                    location["google-place-id"],
                )
            except Exception:
                logging.warning(
                    "could not check %s",
                    location["name"],
                    exc_info=True,
                )
                continue
            if status == "CLOSED_PERMANENTLY" and not location["closed_down"]:
                self.db.setLocationClosedDown(location["key"], True)
                gone.append(location["name"])
            elif status == "OPERATIONAL" and location["closed_down"]:
                self.db.setLocationClosedDown(location["key"], False)
                back.append(location["name"])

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
