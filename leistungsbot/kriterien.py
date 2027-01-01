# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What a location is rated by (#124).

The overall rating, which everything else goes by, is the mean of whatever
somebody rated. The ratings from before there were criteria are overall
ratings without any.
"""

from __future__ import annotations

from leistungsbot import leistungs_config as lc

#: Used unless the configuration says otherwise. Each starts with an emoji:
#: that is all of it there is room for on a phone.
DEFAULT = (
    "🍺 Bier",
    "🍽 Essen",
    "🧾 Service",
    "💶 Preis/Leistung",
    "🛋 Ambiente",
)

#: Telegram takes a hundred buttons, six to a criterion and one to finish
MOST = 16
BEST = 5


def criteria() -> list[str]:
    return list(lc.config.get("rating_criteria") or DEFAULT)[:MOST]


def in_order(names) -> list[str]:
    """! Sorted as in the configuration, former criteria at the end"""
    order = criteria()
    return sorted(
        names,
        key=lambda name: (
            order.index(name) if name in order else len(order),
            name,
        ),
    )
