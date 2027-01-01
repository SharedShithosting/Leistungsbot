# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The numbers behind /statistik.

Only the queries, nothing about telegram, so that whatever shows them next -
the mini app (#110), the yearly slideshow (#112) - gets the same numbers.

Leistungstage that are still to come, today's included, are left out: their
votes are not final and nobody has been there yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from leistungsbot import kriterien
from leistungsbot.db_members import CAME

#: How long the rankings are
TOP = 5

#: `leistungstag.type` in words, see `BotHelper.LeistungsTyp`
TYPES = {1: "normal", 2: "Konkurrenz", 3: "Zusatz", 4: "Jahres"}


@dataclass(frozen=True)
class RatedLocation:
    name: str
    rating: float
    votes: int


@dataclass(frozen=True)
class Visit:
    key: int
    #: of the location, like everything below
    location: int
    name: str
    date: date
    type: int
    rating: float | None
    lat: float
    lng: float
    #: whether the group had not been there before
    first: bool


@dataclass(frozen=True)
class Attendance:
    """! Who came, over the leistungstage with known votes

    Going by the votes, except where an admin knows better (/noshow).
    """

    #: leistungstage whose votes were recorded
    leistungstage: int
    #: average number of people who came
    average: float
    #: the leistungstag most people came to, as (location, date, people)
    biggest: tuple[str, date, int] | None
    #: who came most often, as (name, times)
    regulars: list[tuple[str, int]]


@dataclass(frozen=True)
class Statistik:
    #: number of leistungstage by `leistungstag.type`
    by_type: dict[int, int]
    by_year: dict[int, int]
    #: different locations visited
    locations: int
    top_locations: list[RatedLocation]
    #: the best location by each criterion, see `leistungsbot.kriterien`
    best_by_criterion: dict[str, RatedLocation]
    attendance: Attendance

    @property
    def total(self) -> int:
        return sum(self.by_type.values())


def collect(db, year: int = None, today: date = None) -> Statistik:
    """! Adds up what the database knows

    @param db The `LeistungsDB`
    @param year Only the leistungstage of this year, all of them otherwise.
                A rating has no date, so the best locations of a year are the
                ones visited in it, with every rating they ever got.
    """
    where = '"lt"."date" < ?'
    values: tuple = (today or date.today(),)
    if year is not None:
        where += """ AND strftime('%Y', "lt"."date") = ?"""
        values += (f"{year:04d}",)

    def rows(sql: str) -> list[dict]:
        cursor = db.cursor(dictionary=True)
        cursor.execute(sql.format(where=where, came=CAME), values)
        return db.convert(cursor.fetchall()) or []

    by_type = rows(
        'SELECT "type", COUNT(*) AS "n" FROM "leistungstag" "lt" '
        'WHERE {where} GROUP BY "type" ORDER BY "type";',
    )
    by_year = rows(
        """SELECT CAST(strftime('%Y', "date") AS INTEGER) AS "year", """
        'COUNT(*) AS "n" FROM "leistungstag" "lt" '
        "WHERE {where} GROUP BY 1 ORDER BY 1;",
    )
    locations = rows(
        'SELECT COUNT(DISTINCT "location") AS "n" '
        'FROM "leistungstag" "lt" WHERE {where};',
    )
    top_locations = rows(
        'SELECT "l"."name" AS "name", AVG(MIN("r"."rating", 5)) AS "rating", '
        'COUNT(*) AS "votes" FROM "location_rating" "r" '
        'JOIN "locations" "l" ON "l"."key" = "r"."location" '
        'WHERE "l"."key" IN '
        '(SELECT "location" FROM "leistungstag" "lt" WHERE {where}) '
        'GROUP BY "l"."key" '
        f'ORDER BY "rating" DESC, "votes" DESC, "name" LIMIT {TOP};',
    )
    by_criterion: dict[str, RatedLocation] = {}
    for row in rows(
        'SELECT "r"."criterion" AS "criterion", "l"."name" AS "name", '
        'AVG("r"."rating") AS "rating", COUNT(*) AS "votes" '
        'FROM "criterion_rating" "r" '
        'JOIN "locations" "l" ON "l"."key" = "r"."location" '
        'WHERE "l"."key" IN '
        '(SELECT "location" FROM "leistungstag" "lt" WHERE {where}) '
        'GROUP BY "r"."criterion", "l"."key" '
        'ORDER BY "rating" DESC, "votes" DESC, "l"."name";',
    ):
        # best first, so the first one of each criterion is it
        by_criterion.setdefault(
            row.pop("criterion"),
            RatedLocation(row["name"], row["rating"], row["votes"]),
        )
    return Statistik(
        by_type={row["type"]: row["n"] for row in by_type},
        by_year={row["year"]: row["n"] for row in by_year},
        locations=locations[0]["n"],
        top_locations=[RatedLocation(**row) for row in top_locations],
        best_by_criterion={
            name: by_criterion[name]
            for name in kriterien.in_order(by_criterion)
        },
        attendance=attendance(rows),
    )


def visits(db, year: int = None, today: date = None) -> list[Visit]:
    """! Every leistungstag, in order

    @param year Only those of this year. Whether a visit was the first one
                is about all years nevertheless.
    """
    cursor = db.cursor(dictionary=True)
    cursor.execute(
        'SELECT "lt"."key", "lt"."location", "l"."name", "lt"."date", '
        '"lt"."type", "l"."lat", "l"."lng", '
        '(SELECT AVG(MIN("rating", 5)) FROM "location_rating" '
        'WHERE "location" = "l"."key") AS "rating" '
        'FROM "leistungstag" "lt" '
        'JOIN "locations" "l" ON "l"."key" = "lt"."location" '
        'WHERE "lt"."date" < ? ORDER BY "lt"."date", "lt"."key";',
        (today or date.today(),),
    )
    been_to = set()
    found = []
    for row in db.convert(cursor.fetchall()) or []:
        first = row["location"] not in been_to
        been_to.add(row["location"])
        if year is None or row["date"].year == year:
            found.append(Visit(**row, first=first))
    return found


def attendance(rows) -> Attendance:
    """! The part that needs votes

    A leistungstag from before votes were recorded has no
    `telegram_poll_id`. It is left out rather than counted as one nobody
    came to.
    """
    # biggest first, and the more recent one when two are the same size
    leistungstage = rows(
        'SELECT "l"."name" AS "name", "lt"."date" AS "date", '
        'COUNT("p"."key") AS "people" FROM "leistungstag" "lt" '
        'JOIN "locations" "l" ON "l"."key" = "lt"."location" '
        'LEFT JOIN "participants" "p" '
        'ON "p"."event" = "lt"."key" AND {came} '
        'WHERE {where} AND "lt"."telegram_poll_id" IS NOT NULL '
        'GROUP BY "lt"."key" ORDER BY "people" DESC, "lt"."date" DESC;',
    )
    regulars = rows(
        'SELECT "m"."name" AS "name", COUNT(*) AS "times" '
        'FROM "participants" "p" '
        'JOIN "leistungstag" "lt" ON "lt"."key" = "p"."event" '
        'JOIN "members" "m" ON "m"."key" = "p"."member" '
        'WHERE {where} AND "lt"."telegram_poll_id" IS NOT NULL '
        "AND {came} "
        f'GROUP BY "m"."key" ORDER BY "times" DESC, "name" LIMIT {TOP};',
    )
    people = sum(row["people"] for row in leistungstage)
    biggest = leistungstage[0] if people else None
    return Attendance(
        leistungstage=len(leistungstage),
        average=people / len(leistungstage) if leistungstage else 0,
        biggest=(
            (biggest["name"], biggest["date"], biggest["people"])
            if biggest
            else None
        ),
        regulars=[(row["name"], row["times"]) for row in regulars],
    )
