# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Which locations to offer when a poll is started (#116).

Nothing about telegram or the database in here, so that the mini app (#110)
can offer the same ones.

The candidates are what `LeistungsDB.getWishlist` returns.
"""

from __future__ import annotations

import math
import random

from leistungsbot.rows import Location

#: How many are offered at a time
COUNT = 3


def distance(a: Location, b: Location) -> float:
    """! How far apart two places are, good enough to compare within a city"""
    east = (a.lng - b.lng) * math.cos(math.radians(a.lat))
    return math.hypot(a.lat - b.lat, east)


def waiting_since(candidate: Location) -> tuple:
    """! Sorts by when a location was added

    The ones without a date were there before the bot wrote it down, so they
    come first, in the order of their keys.
    """
    added_at = candidate.added_at
    return added_at is not None, added_at or candidate.key


def suggest(
    candidates: list[Location],
    last: Location | None,
    rng=random,
) -> list[Location]:
    """! The most wanted, the closest and the longest waiting one

    In that order. When two of them are the same location, or one cannot be
    told (no votes, no last leistungstag), the rest is random.

    @param last Where the group went last
    """
    picks = []

    wanted = [c for c in candidates if c.votes]
    if wanted:
        picks.append(max(wanted, key=lambda c: c.votes))
    if last and candidates:
        picks.append(min(candidates, key=lambda c: distance(c, last)))
    if candidates:
        picks.append(min(candidates, key=waiting_since))

    picks += rng.sample(candidates, len(candidates))
    unique: dict[int, Location] = {}
    for candidate in picks:
        unique.setdefault(candidate.key, candidate)
    return list(unique.values())[:COUNT]


def roll(candidates: list[Location], rng=random) -> list[Location]:
    """! Any of them, for when the first suggestions were not it"""
    return rng.sample(candidates, min(COUNT, len(candidates)))
