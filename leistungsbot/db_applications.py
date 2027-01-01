# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The part of `LeistungsDB` that is about people who want to join."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum


class Status(StrEnum):
    """Where an application is at, stored as its value"""

    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"
    #: never decided, and the applicant wanted to try again
    LAPSED = "lapsed"
    #: approved, and in the leistungschat since
    JOINED = "joined"


class ApplicationTables:
    """! Mixed into `LeistungsDB`"""

    def addApplication(
        self,
        user_id: int,
        name: str,
        username: str | None,
        text: str,
    ) -> int:
        """! @returns The key of the application

        Raises `sqlite3.IntegrityError` while another one of theirs is open.
        """
        cursor = self.cursor()
        cursor.execute(
            'INSERT INTO "applications" ("user_id", "name", "username", '
            '"text", "status", "created") VALUES (?, ?, ?, ?, ?, ?);',
            (
                user_id,
                name,
                username,
                text,
                Status.OPEN.value,
                datetime.now(),
            ),
        )
        return cursor.lastrowid

    def removeApplication(self, key: int) -> None:
        """! For one the admins never got to see"""
        self.cursor().execute(
            'DELETE FROM "applications" WHERE "key" = ?;',
            (key,),
        )

    def getApplication(self, key: int) -> dict | None:
        cursor = self.cursor(dictionary=True)
        cursor.execute('SELECT * FROM "applications" WHERE "key" = ?;', (key,))
        return self.application(cursor.fetchone())

    def getLastApplication(self, user_id: int) -> dict | None:
        """! The most recent application of somebody"""
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "applications" WHERE "user_id" = ? '
            'ORDER BY "key" DESC LIMIT 1;',
            (user_id,),
        )
        return self.application(cursor.fetchone())

    def getOpenApplications(self) -> list[dict]:
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "applications" WHERE "status" = ? ORDER BY "key";',
            (Status.OPEN.value,),
        )
        return [self.application(row) for row in cursor.fetchall()]

    def application(self, row) -> dict | None:
        """! Like `convert`, but leaves alone what the applicant wrote

        A text that is nothing but a date would come back as one.
        """
        if row is None:
            return None
        application = dict(row)
        for column in ("created", "decided"):
            application[column] = self.convert(application[column])
        application["status"] = Status(application["status"])
        return application

    def voteOnApplication(
        self,
        application: int,
        user_id: int,
        name: str,
        approve: bool,
    ) -> None:
        """! An admin's vote, which replaces their earlier one"""
        self.cursor().execute(
            'INSERT INTO "application_votes" '
            '("application", "user_id", "name", "approve", "at") '
            "VALUES (?, ?, ?, ?, ?) "
            'ON CONFLICT ("application", "user_id") DO UPDATE SET '
            '"name" = excluded."name", "approve" = excluded."approve", '
            '"at" = excluded."at";',
            (application, user_id, name, int(approve), datetime.now()),
        )

    def getApplicationVotes(self, application: int) -> list[dict]:
        """! As `user_id`, `name` and `approve`, in the order they voted"""
        rows = self.cursor().execute(
            'SELECT "user_id", "name", "approve" FROM "application_votes" '
            'WHERE "application" = ? ORDER BY "at";',
            (application,),
        )
        return [
            {"user_id": user_id, "name": name, "approve": bool(approve)}
            for user_id, name, approve in rows
        ]

    def decideApplication(self, key: int, status: Status) -> bool:
        """! @returns Whether it was still open"""
        cursor = self.cursor()
        cursor.execute(
            'UPDATE "applications" SET "status" = ?, "decided" = ? '
            'WHERE "key" = ? AND "status" = ?;',
            (status.value, datetime.now(), key, Status.OPEN.value),
        )
        return cursor.rowcount == 1

    def banLifted(self, key: int) -> None:
        self.cursor().execute(
            'UPDATE "applications" SET "ban_lifted" = 1 WHERE "key" = ?;',
            (key,),
        )

    def applicantJoined(self, application: dict) -> None:
        """! Turns an approved applicant into a member

        Uses the approval up: whoever leaves has to apply again.
        """
        member = self.rememberMember(
            application["user_id"],
            application["name"],
            seen=False,
        )
        self.setMemberLeft(member, False)
        self.cursor().execute(
            'UPDATE "applications" SET "status" = ? '
            'WHERE "key" = ? AND "status" = ?;',
            (
                Status.JOINED.value,
                application["key"],
                Status.APPROVED.value,
            ),
        )
