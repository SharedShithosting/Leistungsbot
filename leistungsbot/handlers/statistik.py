# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Adding up the leistungstage that already happened."""

from __future__ import annotations

import io
import logging
import re
from datetime import date

from telebot.types import InputFile
from telebot.types import InputMediaPhoto

from leistungsbot import diagramme
from leistungsbot import leistungs_config as lc
from leistungsbot import leistungs_statistik
from leistungsbot import slideshow
from leistungsbot.leistungs_statistik import TYPES


class StatistikHandlers:
    """Adding up the leistungstage that already happened."""

    def statistik(self, message):
        try:
            self.process_statistik(message)
        except Exception as error:
            self.helper.report_error(message, error)

    def year_of(self, message, command: str) -> int | None | bool:
        """! The year behind a command

        @returns `None` without one, and `False` when it is not a year. The
                 sender has been told so then.
        """
        arguments = message.text.split()[1:]
        if not arguments:
            return None
        if len(arguments) > 1 or not re.fullmatch("[0-9]{4}", arguments[0]):
            self.bot.reply_to(
                message,
                f"Soi des a Joahr sei? Probiers mit {command} 2026",
            )
            return False
        return int(arguments[0])

    def process_statistik(self, message) -> None:
        year = self.year_of(message, "/statistik")
        if year is False:
            return

        stats = leistungs_statistik.collect(self.helper.db, year)
        if not stats.total:
            self.bot.reply_to(message, "Do gibts nu nix zum zöhn.")
            return

        # Who goes drinking how often is for the group. The bot answers
        # anybody, so everywhere else the names stay out of it.
        in_the_group = str(message.chat.id) == str(
            lc.config["leistungschat_id"],
        )
        self.bot.send_message(
            message.chat.id,
            self.statistik_text(stats, year, with_names=in_the_group),
        )
        self.send_charts(message.chat.id, stats, year)

    def send_charts(self, chat_id, stats, year) -> None:
        """! The same again as pictures, which the text does without"""
        charts = []
        if len(stats.by_year) > 1:
            charts.append(lambda: diagramme.per_year(stats.by_year))
        if stats.top_locations:
            charts.append(lambda: diagramme.top_rated(stats.top_locations))
        charts.append(
            lambda: diagramme.pub_map(
                leistungs_statistik.visits(self.helper.db, year),
                self.helper.google,
            ),
        )
        pictures = []
        for chart in charts:
            try:
                pictures.append(InputFile(io.BytesIO(chart()), "chart.png"))
            except Exception:
                logging.exception("could not draw a chart")
        if len(pictures) == 1:
            self.bot.send_photo(chat_id, pictures[0])
        elif pictures:
            self.bot.send_media_group(
                chat_id,
                [InputMediaPhoto(picture) for picture in pictures],
            )

    def slideshow(self, message):
        try:
            if self.refused(message):
                return
            year = self.year_of(message, "/slideshow")
            if year is False:
                return
            year = year or slideshow.default_year(date.today())
            if not leistungs_statistik.visits(self.helper.db, year):
                self.bot.reply_to(message, "Do gibts nu nix zum zöhn.")
                return
            if not slideshow.MAKING.acquire(blocking=False):
                self.bot.reply_to(message, "I bastl eh scho an ana.")
                return
            try:
                self.bot.reply_to(message, "I bastl, des dauert a bissl ...")
                self.helper.send_slideshow(message.chat.id, year)
            finally:
                slideshow.MAKING.release()
        except Exception as error:
            self.helper.report_error(message, error)

    def statistik_text(self, stats, year, with_names: bool) -> str:
        title = f"📊 Leistungsstatistik {year or ''}".strip()
        types = ", ".join(
            f"{count} {TYPES.get(type, 'sonstige')}"
            for type, count in stats.by_type.items()
        )
        blocks = [
            [
                title,
                f"Leistungstage: {stats.total} ({types})",
                f"Verschiedene Lokale: {stats.locations}",
            ],
        ]
        if year is None:
            blocks.append(
                ["Pro Joahr:"]
                + [f"{y}: {count}" for y, count in stats.by_year.items()],
            )
        if stats.top_locations:
            blocks.append(
                ["Am besten bewertet:"]
                + [
                    f"{place}. {location.name} "
                    f"{self.helper.get_stars(location.rating)} "
                    f"{location.rating:.2f} ({location.votes}x bewertet)"
                    for place, location in enumerate(stats.top_locations, 1)
                ],
            )
        if stats.best_by_criterion:
            blocks.append(
                ["Des Beste in jeder Disziplin:"]
                + [
                    f"{criterion}: {best.name} {best.rating:.2f}"
                    for criterion, best in stats.best_by_criterion.items()
                ],
            )
        blocks.append(self.attendance_lines(stats.attendance, with_names))
        return "\n\n".join("\n".join(block) for block in blocks)

    def attendance_lines(self, attendance, with_names: bool) -> list[str]:
        if not attendance.leistungstage:
            return ["Wer zuagsogt hot, hob i do nu ned mitgschriebn."]
        lines = [
            f"Zusagen (bei {attendance.leistungstage} mitgschriebn):",
            f"Im Schnitt: {attendance.average:.1f}",
        ]
        if attendance.biggest:
            name, day, people = attendance.biggest
            lines.append(
                f"Rekord: {people} am "
                f"{day.strftime(self.helper.dateformat)} in {name}",
            )
        if with_names and attendance.regulars:
            lines += ["", "Am öftesten zuagsogt:"]
            lines += [
                f"{place}. {name}: {times}x"
                for place, (name, times) in enumerate(attendance.regulars, 1)
            ]
        return lines
