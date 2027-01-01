# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The membership fee, and money in general.

Amounts are whole cents from the moment somebody has typed one, because a
float cannot hold ten cents.
"""

from __future__ import annotations

import re

from leistungsbot import leistungs_config as lc

AMOUNT = re.compile(r"([0-9]{1,5})(?:[.,]([0-9]{1,2}))? ?€?")


def to_cents(text) -> int | None:
    """! What somebody typed, or `None` if that is no amount"""
    amount = AMOUNT.fullmatch(str(text).strip())
    if not amount:
        return None
    cents = int(amount[1]) * 100 + int((amount[2] or "").ljust(2, "0"))
    return cents or None


def euros(cents: int) -> str:
    return f"{cents // 100},{cents % 100:02d} €"


def fee() -> int | None:
    """! What a member pays per year, `None` when that is not configured"""
    return to_cents(lc.config.get("membership_fee"))
