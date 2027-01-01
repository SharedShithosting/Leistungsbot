# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The rules of /leaderboard (#117).

Nothing in here is stored. The points follow from who was there, who rated
what and who suggested which location, so correcting one of those corrects
the points. `members.score` is from before that and is not used.

A leistungstag from before votes were recorded does not count: nobody knows
who was there.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from datetime import date

from leistungsbot.db_members import CAME

#: for being at a leistungstag
ATTENDED = 10
#: for rating a location
RATED = 5
#: for a location one has put on the list and the group then went to
SUGGESTED = 5

#: How many leistungstage are worth a badge. Only the highest one shows.
MILESTONES = (10, 25, 50, 100)


@dataclass
class Standing:
    user_id: int
    name: str
    attended: int = 0
    points: int = 0
    #: leistungstage in a row, up to the most recent one
    streak: int = 0
    badges: list[str] = field(default_factory=list)


def leaderboard(db, year: int = None, today: date = None) -> list[Standing]:
    """! Everybody with at least one point, best first

    @param year Only the leistungstage of this year. A rating and a
                suggestion have no year of their own, they count for every
                year the group was at the location.
    """
    where = '"lt"."date" <= ?'
    values: tuple = (today or date.today(),)
    if year is not None:
        where += """ AND strftime('%Y', "lt"."date") = ?"""
        values += (f"{year:04d}",)

    def rows(sql: str) -> list[tuple]:
        return db.cursor().execute(sql.format(where=where), values).fetchall()

    evenings = rows(
        'SELECT "lt"."key", "lt"."location" FROM "leistungstag" "lt" '
        'WHERE {where} AND "lt"."telegram_poll_id" IS NOT NULL '
        'ORDER BY "lt"."date" DESC, "lt"."key" DESC;',
    )
    attendance: dict[int, set[int]] = {}
    for member, event in rows(
        'SELECT "p"."member", "lt"."key" FROM "participants" "p" '
        'JOIN "leistungstag" "lt" ON "lt"."key" = "p"."event" '
        'WHERE {where} AND "lt"."telegram_poll_id" IS NOT NULL '
        f"AND {CAME};",
    ):
        attendance.setdefault(member, set()).add(event)

    visited = '(SELECT "location" FROM "leistungstag" "lt" WHERE {where})'
    rated = dict(
        rows(
            'SELECT "member", COUNT(*) FROM "location_rating" '
            f'WHERE "location" IN {visited} GROUP BY "member";',
        ),
    )
    suggested = dict(
        rows(
            'SELECT "added_by", COUNT(*) FROM "locations" '
            f'WHERE "key" IN {visited} AND "added_by" IS NOT NULL '
            'GROUP BY "added_by";',
        ),
    )

    standings = []
    for member in db.getMembers():
        events = attendance.get(member["key"], set())
        standing = Standing(member["user_id"], member["name"], len(events))
        standing.points = (
            ATTENDED * len(events)
            + RATED * rated.get(member["key"], 0)
            + SUGGESTED * suggested.get(member["user_id"], 0)
        )
        if not standing.points:
            continue
        standing.streak = streak([key for key, _ in evenings], events)
        standing.badges = badges(evenings, events, year)
        standings.append(standing)
    return sorted(standings, key=lambda s: (-s.points, s.name.casefold()))


def streak(evenings: list[int], attended: set[int]) -> int:
    """! @param evenings Every leistungstag, most recent first"""
    length = 0
    for key in evenings:
        if key not in attended:
            break
        length += 1
    return length


def badges(evenings, attended: set[int], year: int | None) -> list[str]:
    reached = [count for count in MILESTONES if len(attended) >= count]
    result = [f"{reached[-1]} Leistungstage"] if reached else []
    if year is not None:
        everywhere = {location for _, location in evenings}
        been_to = {location for key, location in evenings if key in attended}
        # having been to the only one there was is not much of a feat
        if len(everywhere) > 1 and been_to == everywhere:
            result.append(f"Olle Lokale {year}")
    return result
