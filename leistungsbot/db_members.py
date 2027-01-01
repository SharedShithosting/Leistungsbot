# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The part of `LeistungsDB` that is about people.

Members, what they did at a leistungstag, their roles, and the admin log.
"""

from __future__ import annotations

import json
from datetime import date
from datetime import datetime

from leistungsbot.rows import Leistungstag
from leistungsbot.verein import Role

#: Whether a row of `participants` stands for somebody who was there. The
#: vote decides until an admin has said otherwise.
CAME = 'COALESCE("p"."attended", "p"."coming") = 1'


class MemberTables:
    """! Mixed into `LeistungsDB`"""

    # ──────────────────────────────── members ───────────────────────────────

    def rememberMember(
        self,
        user_id: int,
        name: str,
        seen: bool = True,
    ) -> int:
        """! Makes sure somebody is in the table, under their current name

        Says nothing about whether they are still a member: somebody who
        left may still press a button.

        @param seen Whether it is them who did something just now
        @returns The key of the member
        """
        cursor = self.cursor()
        now = datetime.now()
        cursor.execute(
            'INSERT INTO "members" ("user_id", "name", "joined", '
            '"last_seen") VALUES (?, ?, ?, ?) ON CONFLICT ("user_id") '
            'DO UPDATE SET "name" = excluded."name", "last_seen" = '
            'COALESCE(excluded."last_seen", "last_seen");',
            (user_id, name, now, now if seen else None),
        )
        return cursor.execute(
            'SELECT "key" FROM "members" WHERE "user_id" = ?;',
            (user_id,),
        ).fetchone()[0]

    def getMembers(self, left: bool = False) -> list[dict]:
        """! The current members, or the former ones"""
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            f'SELECT "key", "user_id", COALESCE("name", \'#\' || '
            f'"user_id") AS "name", "joined", "left" FROM "members" '
            f'WHERE "left" IS {"NOT" if left else ""} NULL '
            f'ORDER BY "name" COLLATE NOCASE;',
        )
        return self.convert(cursor.fetchall()) or []

    def getMember(self, key: int) -> dict | None:
        cursor = self.cursor(dictionary=True)
        cursor.execute('SELECT * FROM "members" WHERE "key" = ?;', (key,))
        return self.convert(cursor.fetchone())

    def setMemberLeft(self, key: int, left: bool) -> None:
        """! Leaving also ends whatever role somebody had"""
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            cursor.execute(
                'UPDATE "members" SET "left" = ? WHERE "key" = ?;',
                (datetime.now() if left else None, key),
            )
            if left:
                cursor.execute(
                    'UPDATE "roles" SET "until" = ? '
                    'WHERE "member" = ? AND "until" IS NULL;',
                    (date.today(), key),
                )

    # ────────────────────────────── attendance ──────────────────────────────

    def getAttendance(self, leistungstag_key: int) -> list[dict]:
        """! Everybody who could have been at a leistungstag

        @returns Current members and whoever voted, as `key`, `user_id`,
                 `name`, `voted`, `coming` and `came`
        """
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT "m"."key", "m"."user_id", '
            'COALESCE("m"."name", \'#\' || "m"."user_id") AS "name", '
            '"m"."left", "p"."key" IS NOT NULL AS "voted", '
            'COALESCE("p"."coming", 0) AS "coming", '
            f'COALESCE({CAME}, 0) AS "came" FROM "members" "m" '
            'LEFT JOIN "participants" "p" '
            'ON "p"."member" = "m"."key" AND "p"."event" = ? '
            'WHERE "m"."left" IS NULL OR "p"."key" IS NOT NULL '
            'ORDER BY "name" COLLATE NOCASE;',
            (leistungstag_key,),
        )
        return self.convert(cursor.fetchall()) or []

    def setAttended(self, event: int, member: int, attended: bool) -> None:
        """! What an admin says about somebody, whatever they voted"""
        cursor = self.cursor()
        cursor.execute(
            'UPDATE "participants" SET "attended" = ? '
            'WHERE "event" = ? AND "member" = ?;',
            (int(attended), event, member),
        )
        if not cursor.rowcount:
            cursor.execute(
                'INSERT INTO "participants" '
                '("event", "member", "coming", "attended") '
                "VALUES (?, ?, 0, ?);",
                (event, member, int(attended)),
            )

    def getMissingVoters(self, event: int) -> list[dict] | None:
        """! The members who have not answered the poll of a leistungstag

        @returns `None` when the bot cannot know: the votes on this poll
                 are not recorded, or it is the first one they are recorded
                 on. Whoever has never voted is not a member yet, so at that
                 point a list of names would be missing nearly everybody.
        """
        known = (
            self.cursor()
            .execute(
                'SELECT 1 FROM "leistungstag" WHERE "key" = ? '
                'AND "telegram_poll_id" IS NOT NULL AND EXISTS '
                '(SELECT 1 FROM "participants" WHERE "event" <> ?);',
                (event, event),
            )
            .fetchone()
        )
        if not known:
            return None
        return [m for m in self.getAttendance(event) if not m["voted"]]

    def getUnrated(self, leistungstag: Leistungstag) -> list[dict]:
        """! Who was there and has not rated the location"""
        rated = {
            row[0]
            for row in self.cursor().execute(
                'SELECT "member" FROM "location_rating" '
                'WHERE "location" = ?;',
                (leistungstag.location,),
            )
        }
        return [
            member
            for member in self.getAttendance(leistungstag.key)
            if member["came"] and member["key"] not in rated
        ]

    def setReserved(self, leistungstag_key: int) -> bool:
        """! @returns Whether it was not reserved before"""
        cursor = self.cursor()
        cursor.execute(
            'UPDATE "leistungstag" SET "reserved" = 1 '
            'WHERE "key" = ? AND "reserved" = 0;',
            (leistungstag_key,),
        )
        return cursor.rowcount == 1

    # ───────────────────────────────── roles ────────────────────────────────

    def getRoles(self) -> dict[Role, list[str]]:
        """! Who holds which role right now"""
        cursor = self.cursor()
        cursor.execute(
            'SELECT "r"."role", '
            'COALESCE("m"."name", \'#\' || "m"."user_id") AS "name" '
            'FROM "roles" "r" JOIN "members" "m" ON "m"."key" = "r"."member" '
            'WHERE "r"."until" IS NULL '
            'ORDER BY "r"."role", "name" COLLATE NOCASE;',
        )
        roles: dict[Role, list[str]] = {}
        for role, name in cursor.fetchall():
            roles.setdefault(Role(role), []).append(name)
        return roles

    def getRoleHolders(self, role: Role) -> set[int]:
        """! The keys of the members who hold a role right now"""
        rows = self.cursor().execute(
            'SELECT "member" FROM "roles" '
            'WHERE "role" = ? AND "until" IS NULL;',
            (int(role),),
        )
        return {row[0] for row in rows}

    def toggleRole(self, role: Role, member: int) -> bool:
        """! Gives somebody a role, or takes it away if they have it

        Giving away one that only one person can hold ends the term of
        whoever had it.

        @returns Whether they have it now
        """
        today = date.today()
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            cursor.execute(
                'UPDATE "roles" SET "until" = ? WHERE "role" = ? '
                'AND "member" = ? AND "until" IS NULL;',
                (today, int(role), member),
            )
            if cursor.rowcount:
                return False
            if not role.shared:
                cursor.execute(
                    'UPDATE "roles" SET "until" = ? '
                    'WHERE "role" = ? AND "until" IS NULL;',
                    (today, int(role)),
                )
            cursor.execute(
                'INSERT INTO "roles" ("member", "role", "since") '
                "VALUES (?, ?, ?);",
                (member, int(role), today),
            )
        return True

    # ─────────────────────────────── admin log ──────────────────────────────

    def logAction(
        self,
        user_id: int | None,
        name: str | None,
        action: str,
        leistungstag: int | None,
        details: dict,
    ) -> None:
        """! @param user_id Who did it, `None` for the scheduler"""
        self.cursor().execute(
            'INSERT INTO "admin_log" ("at", "user_id", "name", "action", '
            '"leistungstag", "details") VALUES (?, ?, ?, ?, ?, ?);',
            (
                datetime.now(),
                user_id,
                name,
                action,
                leistungstag,
                json.dumps(details, ensure_ascii=False),
            ),
        )

    def noteSeen(self, user_id: int) -> None:
        """! Somebody wrote to the bot, which does not make them a member"""
        self.cursor().execute(
            'UPDATE "members" SET "last_seen" = ? WHERE "user_id" = ?;',
            (datetime.now(), user_id),
        )

    def getAdminLogFilters(self) -> dict:
        """! Which actions there are in the log, and by whom"""
        cursor = self.cursor()
        actions = cursor.execute(
            'SELECT DISTINCT "action" FROM "admin_log" ORDER BY "action";',
        ).fetchall()
        people = cursor.execute(
            'SELECT "user_id", "name" FROM "admin_log" WHERE "key" IN '
            '(SELECT MAX("key") FROM "admin_log" GROUP BY "user_id") '
            'AND "user_id" IS NOT NULL ORDER BY "name" COLLATE NOCASE;',
        ).fetchall()
        return {
            "actions": [action for (action,) in actions],
            "people": [{"user_id": key, "name": name} for key, name in people],
        }

    def getAdminLog(
        self,
        limit: int,
        action: str | None = None,
        user_id: int | None = None,
        before: int | None = None,
    ) -> list[dict]:
        """! The last entries, newest first

        @param user_id Who did it, 0 for the scheduler
        @param before Only entries older than the one with this key
        """
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "admin_log" '
            'WHERE (:action IS NULL OR "action" = :action) '
            'AND (:user IS NULL OR COALESCE("user_id", 0) = :user) '
            'AND (:before IS NULL OR "key" < :before) '
            'ORDER BY "key" DESC LIMIT :limit;',
            {
                "action": action,
                "user": user_id,
                "before": before,
                "limit": limit,
            },
        )
        entries = self.convert(cursor.fetchall()) or []
        for entry in entries:
            entry["details"] = json.loads(entry["details"])
        return entries
