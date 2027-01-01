# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The part of `LeistungsDB` that is about membership fees.

Every amount is in cents.
"""

from __future__ import annotations

from datetime import datetime


class PaymentTables:
    """! Mixed into `LeistungsDB`"""

    def addPayment(
        self,
        member: int,
        period: int,
        amount: int,
        recorded_by: int,
        fee: int,
        button: str | None = None,
    ) -> int | None:
        """! Writes down that somebody paid

        @param recorded_by The telegram user who took the money
        @param button What tells the button from others, if one was pressed
        @returns The key, or `None` if they have paid `fee` already, or that
                 button has been pressed before
        """
        cursor = self.cursor()
        # one statement, because the button may be pressed twice at once
        cursor.execute(
            'INSERT OR IGNORE INTO "payments" ("member", "period", '
            '"amount", "paid_at", "recorded_by", "button") '
            "SELECT ?, ?, ?, ?, ?, ? WHERE "
            '(SELECT COALESCE(SUM("amount"), 0) FROM "payments" '
            'WHERE "member" = ? AND "period" = ?) < ?;',
            (
                member,
                period,
                amount,
                datetime.now(),
                recorded_by,
                button,
                member,
                period,
                fee,
            ),
        )
        return cursor.lastrowid if cursor.rowcount else None

    def getPayment(self, key: int) -> dict | None:
        cursor = self.cursor(dictionary=True)
        cursor.execute('SELECT * FROM "payments" WHERE "key" = ?;', (key,))
        return self.convert(cursor.fetchone())

    def removePayment(self, key: int) -> bool:
        """! @returns Whether it was still there"""
        cursor = self.cursor()
        cursor.execute('DELETE FROM "payments" WHERE "key" = ?;', (key,))
        return cursor.rowcount == 1

    def getPaid(self, period: int) -> dict[int, int]:
        """! What each member has paid for a year, by their key"""
        rows = self.cursor().execute(
            'SELECT "member", SUM("amount") FROM "payments" '
            'WHERE "period" = ? GROUP BY "member";',
            (period,),
        )
        return dict(rows.fetchall())
