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

from leistungsbot import leistungs_config as lc
from leistungsbot.rows import Leistungstag

#: The hour at which the evening before is over, if nothing else is configured
EVENING_ENDS = 12

#: The kinds of photo: the two every leistungstag has, and everything else
GROUP = "gruppe"
SIGNATURE = "unterschrift"
ALBUM = "album"


class MemoryTables:
    """! Mixed into `LeistungsDB`"""

    def getLeistungstagAt(self, when: datetime) -> Leistungstag | None:
        """! The leistungstag that was going on

        The one of the day, except that the one of the day before is not
        over at midnight.
        """
        ends = lc.config.get("evening_ends")
        ends = EVENING_ENDS if ends is None else ends
        days = [when.date()]
        if when.hour < ends:
            days.insert(0, when.date() - timedelta(days=1))
        for day in days:
            leistungstage = self.getLeistungstageByDate(day)
            if leistungstage:
                return leistungstage[0]
        return None

    # ──────────────────────────────── photos ────────────────────────────────

    def getPhotos(self, leistungstag: int) -> list[dict]:
        """! The official ones first, then the album in order"""
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "leistungstag_photos" WHERE "leistungstag" = ? '
            """ORDER BY "kind" = 'album', "kind", "sent_at", "key";""",
            (leistungstag,),
        )
        return self.convert(cursor.fetchall()) or []

    def getPhoto(self, key: int) -> dict | None:
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "leistungstag_photos" WHERE "key" = ?;',
            (key,),
        )
        return self.convert(cursor.fetchone())

    def addPhoto(
        self,
        leistungstag: int,
        kind: str,
        file,
        document: bool,
        sender: int | None,
        sent_at: datetime,
        message_id: int | None = None,
    ) -> None:
        """! Keeps a photo, and the official ones only once each

        @param file What telegram calls it, a `PhotoSize` or a `Document`
        """
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            if kind != ALBUM:
                # the one it replaces, and itself if it is in the album
                cursor.execute(
                    'DELETE FROM "leistungstag_photos" '
                    'WHERE "leistungstag" = ? '
                    'AND ("kind" = ? OR "file_unique_id" = ?);',
                    (leistungstag, kind, file.file_unique_id),
                )
            cursor.execute(
                'INSERT OR IGNORE INTO "leistungstag_photos" '
                '("leistungstag", "kind", "file_id", "file_unique_id", '
                '"document", "sender", "sent_at", "message_id") '
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    leistungstag,
                    kind,
                    file.file_id,
                    file.file_unique_id,
                    int(document),
                    sender,
                    sent_at,
                    message_id,
                ),
            )

    def getAlbumPhoto(self, message_id: int) -> dict | None:
        """! What a message in the leistungschat added to an album"""
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "leistungstag_photos" '
            'WHERE "message_id" = ? AND "kind" = ?;',
            (message_id, ALBUM),
        )
        return self.convert(cursor.fetchone())

    def removePhoto(self, key: int) -> None:
        self.cursor().execute(
            'DELETE FROM "leistungstag_photos" WHERE "key" = ?;',
            (key,),
        )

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
                leistungstag.key if leistungstag else None,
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

    def getQuotesOfYear(self, year: int) -> list[dict]:
        return self.quotes(
            """WHERE strftime('%Y', "said") = ? """ 'ORDER BY "said", "key"',
            (f"{year:04d}",),
        )

    def removeQuote(self, key: int) -> None:
        self.cursor().execute('DELETE FROM "quotes" WHERE "key" = ?;', (key,))
