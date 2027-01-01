# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What a leistungstag and a location are, once out of the database (#95).

The `from_row` methods are the only place that knows what the columns are
called. Everybody else uses the attributes, where a typo is found by more
than the evening it breaks.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date
from datetime import datetime
from enum import IntEnum


class LeistungsTyp(IntEnum):
    NORMAL = 1
    KONKURENZ = 2
    ZUSATZ = 3
    JAHRES = 4


KNOWN = {int(type): type for type in LeistungsTyp}


@dataclass(frozen=True)
class Leistungstag:
    key: int
    #: The key of the location
    location: int
    date: date
    #: The message the poll is in
    poll_id: int
    venue_id: int
    type: LeistungsTyp
    closed: bool = False
    #: The poll itself, which is what a vote refers to. `None` on the ones
    #: from before the votes were recorded.
    telegram_poll_id: str | None = None
    #: Whether somebody has called the place
    reserved: bool = False

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Leistungstag:
        return cls(
            key=row["key"],
            location=row["location"],
            # some old ones have a time
            date=date.fromisoformat(row["date"][:10]),
            poll_id=row["poll_id"],
            venue_id=row["venue_id"],
            # a row nobody can name must not take the whole list with it
            type=KNOWN.get(row["type"], row["type"]),
            closed=bool(row["closed"]),
            telegram_poll_id=row["telegram_poll_id"],
            reserved=bool(row["reserved"]),
        )


@dataclass(frozen=True)
class Location:
    key: int
    name: str
    #: What google calls it
    place_id: str
    address: str
    phone: str | None
    url: str
    lat: float
    lng: float
    #: Whether there has been a leistungstag, or is about to be one
    visited: bool = False
    #: Out of business, according to google
    closed_down: bool = False
    #: Who put it on the list, a telegram user id, and when
    added_by: int | None = None
    added_at: datetime | None = None
    #: How many want to go there
    votes: int = 0

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Location:
        """! @param row With the computed `been_there` and `votes`

        There is a column "visited" as well, which only older versions wrote.
        """
        added_at = row["added_at"]
        return cls(
            key=row["key"],
            name=row["name"],
            place_id=row["google-place-id"],
            address=row["address"],
            phone=row["phone"],
            url=row["url"],
            lat=row["lat"],
            lng=row["lng"],
            visited=bool(row["been_there"]),
            closed_down=bool(row["closed_down"]),
            added_by=row["added_by"],
            added_at=datetime.fromisoformat(added_at) if added_at else None,
            votes=row["votes"],
        )
