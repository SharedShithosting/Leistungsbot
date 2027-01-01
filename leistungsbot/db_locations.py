# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The part of `LeistungsDB` that is about choosing a location.

The wish list with its votes, looking something up, and the nominations for
the Jahresleistungstag.
"""

from __future__ import annotations

from datetime import date
from datetime import datetime

from leistungsbot.rows import Location

#: Whether the group has been to a location, or is about to go. Asked of the
#: leistungstage rather than stored (#58): a flag next to them was one more
#: thing every writer had to remember, and purging one of two visits cleared
#: it.
VISITED = (
    'EXISTS (SELECT 1 FROM "leistungstag" '
    'WHERE "leistungstag"."location" = "locations"."key")'
)


class LocationTables:
    """! Mixed into `LeistungsDB`"""

    # ─────────────────────────────── wish list ──────────────────────────────

    def locations(self, rest: str, values: tuple = ()) -> list[Location]:
        """! @param rest What follows the `FROM`"""
        rows = self.cursor(dictionary=True).execute(
            f'SELECT *, {VISITED} AS "been_there", '
            '(SELECT COUNT(*) FROM "location_votes" '
            'WHERE "location" = "locations"."key") AS "votes" '
            f'FROM "locations" {rest};',
            values,
        )
        return [Location.from_row(row) for row in rows.fetchall()]

    def getWishlist(self) -> list[Location]:
        """! The locations to choose from, most wanted first

        Votes are kept when the group has been there,
        the location just is not on this list any more.
        """
        return self.locations(
            f'WHERE NOT {VISITED} AND "closed_down" = 0 '
            'ORDER BY "votes" DESC, "name" COLLATE NOCASE',
        )

    def getLocationVotes(self, location: int) -> int:
        cursor = self.cursor()
        return cursor.execute(
            'SELECT COUNT(*) FROM "location_votes" WHERE "location" = ?;',
            (location,),
        ).fetchone()[0]

    def getVotedLocations(self, user_id: int) -> set[int]:
        """! The keys of the locations somebody wants to go to"""
        rows = self.cursor().execute(
            'SELECT "location" FROM "location_votes" WHERE "member" = '
            '(SELECT "key" FROM "members" WHERE "user_id" = ?);',
            (user_id,),
        )
        return {row[0] for row in rows}

    def toggleLocationVote(self, location: int, member: int) -> bool:
        """! @returns Whether the member wants to go there now"""
        cursor = self.cursor()
        cursor.execute(
            'DELETE FROM "location_votes" '
            'WHERE "location" = ? AND "member" = ?;',
            (location, member),
        )
        if cursor.rowcount:
            return False
        cursor.execute(
            'INSERT OR IGNORE INTO "location_votes" ("location", "member") '
            "VALUES (?, ?);",
            (location, member),
        )
        return True

    def getVisits(self) -> list[dict]:
        """! Every leistungstag with the `name` and `rating` of its location

        Followed by the locations without one, whose `date` is `None`.
        """
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT "l"."key", "l"."name", "l"."closed_down", "lt"."date", '
            '(SELECT AVG(MIN("rating", 5)) FROM "location_rating" '
            'WHERE "location" = "l"."key") AS "rating" '
            'FROM "locations" "l" LEFT JOIN "leistungstag" "lt" '
            'ON "lt"."location" = "l"."key" '
            'ORDER BY "lt"."date" IS NULL, "lt"."date", "l"."name";',
        )
        return self.convert(cursor.fetchall()) or []

    # ────────────────────────────── nominations ─────────────────────────────

    def getVisitedInYear(
        self,
        year: int,
        except_type: int,
        today: date,
    ) -> list[dict]:
        """! The locations of a year, as `nomination.options` wants them

        @param except_type The kind of leistungstag that does not count
        """
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT "l"."key", "l"."name", MAX("lt"."date") AS "last", '
            '(SELECT AVG(MIN("rating", 5)) FROM "location_rating" '
            'WHERE "location" = "l"."key") AS "rating" '
            'FROM "leistungstag" "lt" '
            'JOIN "locations" "l" ON "l"."key" = "lt"."location" '
            """WHERE strftime('%Y', "lt"."date") = ? AND "lt"."date" <= ? """
            'AND "lt"."type" <> ? AND "l"."closed_down" = 0 '
            'GROUP BY "l"."key";',
            (f"{year:04d}", today, except_type),
        )
        return self.convert(cursor.fetchall()) or []

    def addNomination(
        self,
        year: int,
        poll_id: int,
        locations: list[int],
    ) -> int:
        """! Writes a nomination poll down

        @param poll_id The id of the message the poll is in
        @param locations What the options stand for, in their order
        """
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            cursor.execute(
                'INSERT INTO "nominations" ("year", "poll_id", "created") '
                "VALUES (?, ?, ?);",
                (year, poll_id, datetime.now()),
            )
            key = cursor.lastrowid
            cursor.executemany(
                'INSERT INTO "nomination_options" '
                '("nomination", "position", "location") VALUES (?, ?, ?);',
                [
                    (key, position, location)
                    for position, location in enumerate(locations)
                ],
            )
        return key

    def getNomination(self) -> dict | None:
        """! The most recent nomination

        With its `options` in the order of the poll, each with the `key` and
        the `name` of the location and its `votes`.
        """
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "nominations" ORDER BY "key" DESC LIMIT 1;',
        )
        nomination = self.convert(cursor.fetchone())
        if nomination is None:
            return None
        cursor.execute(
            'SELECT "l"."key", "l"."name", "o"."votes" '
            'FROM "nomination_options" "o" '
            'JOIN "locations" "l" ON "l"."key" = "o"."location" '
            'WHERE "o"."nomination" = ? ORDER BY "o"."position";',
            (nomination["key"],),
        )
        nomination["options"] = self.convert(cursor.fetchall()) or []
        return nomination

    def getNominationWinners(self, year: int) -> list[str]:
        """! What was voted the best of a year, several when it was a tie"""
        rows = self.cursor().execute(
            'SELECT "l"."name", "o"."votes" FROM "nomination_options" "o" '
            'JOIN "locations" "l" ON "l"."key" = "o"."location" '
            'WHERE "o"."nomination" = (SELECT MAX("key") FROM "nominations" '
            'WHERE "year" = ? AND "closed" = 1) AND "o"."votes" > 0 '
            'ORDER BY "o"."votes" DESC, "o"."position";',
            (year,),
        )
        options = rows.fetchall()
        return [name for name, votes in options if votes == options[0][1]]

    def closeNomination(self, key: int, votes: list[int]) -> None:
        """! @param votes One number per option, in the order of the poll"""
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            cursor.execute(
                'UPDATE "nominations" SET "closed" = 1 WHERE "key" = ?;',
                (key,),
            )
            cursor.executemany(
                'UPDATE "nomination_options" SET "votes" = ? '
                'WHERE "nomination" = ? AND "position" = ?;',
                [(count, key, i) for i, count in enumerate(votes)],
            )
