# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Who was at a leistungstag, and what follows from that."""

from __future__ import annotations

import re
from datetime import date
from datetime import datetime

from leistungsbot import adminlog
from leistungsbot import leistungs_config as lc
from leistungsbot import leistungs_punkte
from leistungsbot.states import LeistungsState


class AttendanceHandlers:
    """Who was at a leistungstag, and what follows from that."""

    # ────────────────────────────── reservation ─────────────────────────────

    def press_reserved(self, call, val) -> bool:
        db = self.helper.db
        key, asked_about = val
        leistungstag = db.getLeistungstag(key)
        if leistungstag and leistungstag["location"] != asked_about:
            name = db.getLocationName(leistungstag["location"])
            self.bot.send_message(
                call.message.chat.id,
                f"Der Leistungstag is jetzt in {name}. Host durt a reserviert?",
                reply_markup=self.helper.reserved_button(leistungstag),
            )
            return False
        if leistungstag is None or not db.setReserved(key):
            self.bot.send_message(
                call.message.chat.id,
                "Des woa scho erledigt.",
            )
            return False
        name = db.getLocationName(leistungstag["location"])
        day = leistungstag["date"].strftime(self.helper.dateformat)
        self.helper.log_action(
            call.from_user,
            adminlog.RESERVED,
            key,
            location=name,
        )
        self.bot.send_message(
            lc.config["leistungschat_id"],
            f"Da Tisch fian {day} in {name} is reserviert!",
            reply_to_message_id=leistungstag["poll_id"],
        )
        return False

    # ──────────────────────────────── no-shows ──────────────────────────────

    def noshow(self, message):
        try:
            if self.refused(message):
                return
            latest = self.helper.db.getLeistungsTags(
                max_results=1,
                before=datetime.now(),
            )
            if not latest:
                self.bot.reply_to(message, "Do woa nu kan Leistungstag.")
                return
            self.helper.ask_who_came(message.chat.id, latest[0])
        except Exception as error:
            self.helper.report_error(message, error)

    def press_noshow(self, call, val) -> bool:
        """! Turns around whether somebody was there"""
        event, member = val
        attendance = self.helper.db.getAttendance(event)
        (person,) = [m for m in attendance if m["key"] == member]
        self.helper.db.setAttended(event, member, not person["came"])
        self.show_attendance(call, event)
        return True

    def press_noshow_more(self, call, event) -> bool:
        self.show_attendance(call, event, everybody=True)
        return True

    def press_noshow_done(self, call, event) -> bool:
        attendance = self.helper.db.getAttendance(event)
        leistungstag = self.helper.db.getLeistungstag(event)
        self.helper.log_action(
            call.from_user,
            "noshow",
            event,
            no_show=[
                m["name"] for m in attendance if m["coming"] and not m["came"]
            ],
            unannounced=[
                m["name"] for m in attendance if m["came"] and not m["coming"]
            ],
            location=self.helper.db.getLocationName(leistungstag["location"]),
        )
        return False

    def show_attendance(self, call, event, everybody: bool = False) -> None:
        self.helper.edit_buttons(
            call.message,
            self.helper.attendance_keyboard(event, everybody),
        )

    # ──────────────────────────────── ratings ───────────────────────────────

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
        """! Starts the same conversation as /rate_location

        @param update The message or button press that asked for it
        @returns Whether there is such a leistungstag in the past
        """
        leistungstag = self.helper.db.getLeistungstag(key)
        if leistungstag is None or leistungstag["date"] > date.today():
            return False
        self.start_rating(update, chat.id, leistungstag)
        return True

    def start_rating(self, update, chat_id, leistungstag) -> None:
        self.helper.send_location_info2(chat_id, leistungstag["location"])
        self.bot.send_message(
            chat_id,
            "Wiafü Monde wüst erm geben?",
            reply_markup=self.helper.rating_keyboard(),
        )
        self.context_of(update).rating = leistungstag
        self.bot.set_state(
            update.from_user.id,
            LeistungsState.rateLocation,
            chat_id,
        )

    # ─────────────────────────────── leaderboard ────────────────────────────

    def leaderboard(self, message):
        try:
            year = self.year_of(message, "/leaderboard")
            if year is False:
                return
            standings = leistungs_punkte.leaderboard(self.helper.db, year)
            # like /statistik: names are for the group, anybody else may
            # look up themselves
            in_the_group = str(message.chat.id) == str(
                lc.config["leistungschat_id"],
            )
            lines = [
                f"{place}. "
                + self.standing_text(
                    standing,
                    standing.name if in_the_group else "Du",
                )
                for place, standing in enumerate(standings, 1)
                if in_the_group or standing.user_id == message.from_user.id
            ]
            if not lines:
                self.bot.reply_to(message, "Do gibts nu nix zum zöhn.")
                return
            self.helper.send_lines(
                message.chat.id,
                [f"🏆 Leaderboard {year or ''}".strip(), *lines],
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def standing_text(self, standing, name: str) -> str:
        text = f"{name}: {standing.points} Punkte"
        if standing.streak > 1:
            text += f", 🔥 {standing.streak} in Serie"
        if standing.badges:
            text += f", 🏅 {', '.join(standing.badges)}"
        return text
