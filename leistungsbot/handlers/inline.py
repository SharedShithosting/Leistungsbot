# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""`@<bot> <query>` in any chat: share one of the locations.

Only for people in the leistungschat. An inline query comes from any user in
any chat, and where the group goes and what it thinks of a place is theirs to
share.
"""

from __future__ import annotations

import logging
from datetime import date

from telebot.types import InlineKeyboardButton
from telebot.types import InlineKeyboardMarkup
from telebot.types import InlineQueryResultsButton
from telebot.types import InlineQueryResultVenue

#: The most results telegram takes
MAX_RESULTS = 50
#: How many locations an empty query shows
RECENT = 10
#: How many visits are listed with their date
DATES = 3
#: Seconds telegram keeps an answer, short because of new ratings
CACHE_TIME = 30


class InlineHandlers:
    def inline_query(self, query) -> None:
        try:
            self.answer_inline(query)
        except Exception:
            # nobody would see an answer, and it comes with every letter
            logging.exception("an inline query failed")

    def answer_inline(self, query) -> None:
        button = None
        results = []
        if self.helper.in_the_leistungschat(query.from_user.id):
            results = self.inline_results(query.query.strip())
        else:
            button = InlineQueryResultsButton(
                "Nur für Leit ausm Leistungschat",
                start_parameter="beitreten",
            )
        self.bot.answer_inline_query(
            query.id,
            results,
            cache_time=CACHE_TIME,
            is_personal=True,
            button=button,
        )

    def inline_results(self, query: str) -> list[InlineQueryResultVenue]:
        """! The locations called something like that, or the latest ones"""
        visits: dict[int, list[date]] = {}
        ratings = {}
        names = {}
        for visit in self.helper.db.getVisits():
            key = visit["key"]
            names[key] = visit["name"]
            ratings[key] = visit["rating"]
            dates = visits.setdefault(key, [])
            if visit["date"] and visit["date"] <= date.today():
                dates.append(visit["date"])

        if query:
            found = [
                key
                for key, name in names.items()
                if query.casefold() in name.casefold()
            ][:MAX_RESULTS]
        else:
            found = sorted(
                (key for key, dates in visits.items() if dates),
                key=lambda key: visits[key][-1],
                reverse=True,
            )[:RECENT]
        return [
            self.inline_venue(key, visits[key], ratings[key]) for key in found
        ]

    def inline_venue(
        self,
        key: int,
        dates: list[date],
        rating: float | None,
    ) -> InlineQueryResultVenue:
        info = self.helper.db.getLocationInfoByKey(key)
        # a venue shows nothing but its title and this
        facts = [info["address"]]
        if dates:
            days = [
                day.strftime(self.helper.dateformat) for day in dates[-DATES:]
            ]
            facts.append(f"{len(dates)}x do gwesn: {', '.join(days)}")
        else:
            facts.append("do woan ma nu nie")
        if rating is not None:
            facts.append(f"{rating:.2f}/5")
        markup = InlineKeyboardMarkup()
        markup.add(InlineKeyboardButton("🗺 Google Maps", url=info["url"]))
        return InlineQueryResultVenue(
            str(key),
            info["name"],
            info["lat"],
            info["lng"],
            " · ".join(facts),
            google_place_id=info["google-place-id"],
            reply_markup=markup,
        )
