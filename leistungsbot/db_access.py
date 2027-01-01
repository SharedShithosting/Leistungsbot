# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Exceptions from who is an admin, and the chats the bot is in."""

from __future__ import annotations

from datetime import datetime


class AccessTables:
    """! Mixed into `LeistungsDB`"""

    # ───────────────────────────────── access ───────────────────────────────

    def getAccess(self, user_id: int) -> bool | None:
        """! What an owner has decided about somebody's admin rights

        @returns `None` if it is up to telegram
        """
        row = (
            self.cursor()
            .execute(
                'SELECT "admin" FROM "access" WHERE "user_id" = ?;',
                (user_id,),
            )
            .fetchone()
        )
        return None if row is None else bool(row[0])

    def getAccessList(self) -> dict[int, bool]:
        rows = self.cursor().execute('SELECT "user_id", "admin" FROM "access"')
        return {user_id: bool(admin) for user_id, admin in rows}

    def setAccess(self, user_id: int, admin: bool | None) -> None:
        """! @param admin `None` leaves it to telegram again"""
        cursor = self.cursor()
        if admin is None:
            cursor.execute(
                'DELETE FROM "access" WHERE "user_id" = ?;',
                (user_id,),
            )
            return
        cursor.execute(
            'INSERT OR REPLACE INTO "access" ("user_id", "admin") '
            "VALUES (?, ?);",
            (user_id, int(admin)),
        )

    def getUserOverview(self) -> list[dict]:
        """! Everybody the bot knows, with what they did so far"""
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT "m"."key", "m"."user_id", COALESCE("m"."name", '
            '\'#\' || "m"."user_id") AS "name", "m"."joined", "m"."left", '
            '"m"."last_seen", (SELECT COUNT(*) FROM "location_rating" '
            'WHERE "member" = "m"."key") AS "ratings", '
            '(SELECT COUNT(*) FROM "participants" '
            'WHERE "member" = "m"."key") AS "votes" '
            'FROM "members" "m" '
            'ORDER BY "m"."left" IS NOT NULL, "name" COLLATE NOCASE;',
        )
        return self.convert(cursor.fetchall()) or []

    # ───────────────────────────────── chats ────────────────────────────────

    def noteChat(self, chat_id: int, title: str, present: bool) -> None:
        """! Writes down that the bot is in a chat, or is not anymore"""
        self.cursor().execute(
            'INSERT INTO "chats" ("chat_id", "title", "present", "updated") '
            'VALUES (?, ?, ?, ?) ON CONFLICT ("chat_id") DO UPDATE SET '
            '"title" = excluded."title", "present" = excluded."present", '
            '"updated" = excluded."updated";',
            (chat_id, title, int(present), datetime.now()),
        )

    def setChatAllowed(self, chat_id: int, allowed: bool) -> None:
        self.cursor().execute(
            'INSERT INTO "chats" ("chat_id", "title", "present", "allowed", '
            '"updated") VALUES (?, ?, 0, ?, ?) '
            'ON CONFLICT ("chat_id") DO UPDATE SET '
            '"allowed" = excluded."allowed";',
            (chat_id, str(chat_id), int(allowed), datetime.now()),
        )

    def getChatAllowed(self, chat_id: int) -> bool | None:
        """! @returns `None` if no owner has decided about it"""
        row = (
            self.cursor()
            .execute(
                'SELECT "allowed" FROM "chats" WHERE "chat_id" = ?;',
                (chat_id,),
            )
            .fetchone()
        )
        return None if row is None or row[0] is None else bool(row[0])

    def getChats(self) -> list[dict]:
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "chats" ORDER BY "present" DESC, '
            '"title" COLLATE NOCASE;',
        )
        # not `convert`, a chat may be called like a date
        return [dict(row) for row in cursor.fetchall()]
