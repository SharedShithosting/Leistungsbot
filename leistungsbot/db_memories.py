# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The part of `LeistungsDB` that is about what is left of an evening."""

from __future__ import annotations

from datetime import datetime
from datetime import timedelta

#: An evening goes on until noon of the next day
UNTIL_NOON = timedelta(hours=12)


class MemoryTables:
    """! Mixed into `LeistungsDB`"""

    def getLeistungstagAt(self, when: datetime) -> dict | None:
        """! The leistungstag that was going on, from noon to noon"""
        evening = self.getLeistungstageByDate((when - UNTIL_NOON).date())
        return evening[0] if evening else None

    # ──────────────────────────────── quotes ────────────────────────────────

    def addQuote(
        self,
        user_id: int | None,
        name: str,
        text: str,
        message_id: int,
        said: datetime,
        saved_by: int,
    ) -> int | None:
        """! @returns The key, or `None` if it has been saved before"""
        leistungstag = self.getLeistungstagAt(said)
        cursor = self.cursor()
        cursor.execute(
            'INSERT OR IGNORE INTO "quotes" ("user_id", "name", "text", '
            '"message_id", "said", "saved_by", "saved_at", "leistungstag") '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
            (
                user_id,
                name,
                text,
                message_id,
                said,
                saved_by,
                datetime.now(),
                leistungstag["key"] if leistungstag else None,
            ),
        )
        return cursor.lastrowid if cursor.rowcount else None

    def quotes(self, rest: str, values: tuple = ()) -> list[dict]:
        cursor = self.cursor(dictionary=True)
        cursor.execute(f'SELECT * FROM "quotes" {rest};', values)
        # not `convert`, which would take a quote that is a date for one
        return [
            {**dict(row), "said": datetime.fromisoformat(row["said"])}
            for row in cursor.fetchall()
        ]

    def getQuote(self, key: int) -> dict | None:
        found = self.quotes('WHERE "key" = ?', (key,))
        return found[0] if found else None

    def getRandomQuote(self) -> dict | None:
        found = self.quotes("ORDER BY RANDOM() LIMIT 1")
        return found[0] if found else None

    def getQuotes(self, leistungstag: int) -> list[dict]:
        return self.quotes(
            'WHERE "leistungstag" = ? ORDER BY "said", "key"',
            (leistungstag,),
        )

    def removeQuote(self, key: int) -> None:
        self.cursor().execute('DELETE FROM "quotes" WHERE "key" = ?;', (key,))
