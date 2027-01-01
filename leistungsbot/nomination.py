# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Which locations can become the Jahresleistungstag (#113)."""

from __future__ import annotations

from datetime import date

#: What a telegram poll takes
MIN_OPTIONS = 2
MAX_OPTIONS = 10
MAX_OPTION_LENGTH = 100


def default_year(today: date) -> int:
    """! The year a poll without one is about: in January, the last one"""
    return today.year - 1 if today.month == 1 else today.year


def options(visits: list[dict]) -> list[dict]:
    """! The candidates, in the order the group was there

    When there are more than a poll can hold, the best rated ones are in,
    and of two that are equally good the one visited more recently. A
    location nobody has rated comes after all that were.

    @param visits One entry per location, with `last` (the date of the last
                  visit in that year) and `rating` (the average, or `None`)
    """
    best = sorted(
        visits,
        key=lambda visit: (visit["rating"] or 0, visit["last"]),
        reverse=True,
    )
    return sorted(best[:MAX_OPTIONS], key=lambda visit: visit["last"])


def label(name: str) -> str:
    if len(name) <= MAX_OPTION_LENGTH:
        return name
    return name[: MAX_OPTION_LENGTH - 1] + "…"
