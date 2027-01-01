# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The database, on SQLite.

One file, no server. The method names and return shapes are the ones the
rest of the bot already expects, so this is a swap of the storage engine and
not of the interface.

Two SQLite specifics worth knowing:

* dates are stored as ISO strings and read back as `datetime.date` /
  `datetime.datetime` by :meth:`LeistungsDB.convert`, because the callers do
  arithmetic and `strftime` on them
* foreign keys are off by default and have to be switched on per connection
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from datetime import date
from datetime import datetime
from enum import Enum
from enum import auto
from pathlib import Path

from leistungsbot import leistungs_config as lc
from leistungsbot.db_applications import ApplicationTables
from leistungsbot.db_locations import VISITED
from leistungsbot.db_locations import LocationTables
from leistungsbot.db_members import CAME
from leistungsbot.db_members import MemberTables
from leistungsbot.db_memories import MemoryTables
from leistungsbot.db_payments import PaymentTables
from leistungsbot.google_place import Places
from leistungsbot.leistungs_returns import LeistungsReturnCodes

SCHEMA = Path(__file__).parent / "schema.sql"

#: Columns that joined a table after databases with that table were already
#: in use. `CREATE TABLE IF NOT EXISTS` does not touch those, so `connect`
#: adds whatever is missing. (table, column, declaration)
ADDED_COLUMNS = (
    ("members", "name", "TEXT"),
    ("locations", "closed_down", "INTEGER NOT NULL DEFAULT 0"),
    ("locations", "added_by", "INTEGER"),
    ("locations", "added_at", "TIMESTAMP"),
    ("leistungstag", "reserved", "INTEGER NOT NULL DEFAULT 0"),
    ("participants", "attended", "INTEGER"),
    ("leistungstag", "telegram_poll_id", "TEXT"),
    ("participants", "coming", "INTEGER NOT NULL DEFAULT 1"),
)

DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(\.\d+)?")

sqlite3.register_adapter(date, lambda value: value.isoformat())
sqlite3.register_adapter(datetime, lambda value: value.isoformat(sep=" "))


class LeistungsTagState(Enum):
    NONE = 0
    OPEN = 1
    CLOSED = 2


class Change(Enum):
    """! What happened to a leistungstag, for whoever is listening

    Announced by the four methods that write to the table. Closing a poll
    and moving a leistungstag to another location are both `UPDATED`: from
    the outside they are the same thing, a row that now says something else.
    """

    CREATED = auto()
    UPDATED = auto()
    REMOVED = auto()


class LeistungsDB(
    MemberTables,
    ApplicationTables,
    LocationTables,
    MemoryTables,
    PaymentTables,
):
    def __init__(self, file: Path | None = None):
        """! @param file Another database than the configured one. It has to
        exist: a copy that was deleted must not come back empty.
        """
        self.file = file
        self.google = Places()
        self.connections = threading.local()
        #: Called with (`Change`, the leistungstag row) after every write to
        #: the table. The calendar sync is the reason this exists - see
        #: `leistungsbot.leistungs_calendar` - and the alternative was for
        #: every caller of `closeLeistungstag` to remember to say so.
        self.listeners: list = []
        self.connect()

    # ─────────────────────────────── listeners ──────────────────────────────

    def subscribe(self, listener) -> None:
        """! Hands `listener` every later change to the leistungstag table"""
        self.listeners.append(listener)

    def announce(self, change: Change, leistungstag: dict | None) -> None:
        """! Tells the listeners about one write

        Swallows whatever a listener raises. The write has already happened,
        and a calendar that is having a bad day must not turn a successful
        poll into a failed command.
        """
        if not leistungstag:
            return
        for listener in self.listeners:
            try:
                listener(change, leistungstag)
            except Exception:
                logging.exception(
                    "a listener failed on %s of leistungstag %s",
                    change.name.lower(),
                    leistungstag.get("key"),
                )

    # ────────────────────────────── connection ──────────────────────────────

    @property
    def mydb(self) -> sqlite3.Connection | None:
        """! The connection belonging to the calling thread

        sqlite refuses a connection that was opened on another thread, and
        telebot runs handlers on several. They used to share one attribute
        and reopen it whenever it turned out to be somebody else's, so two
        of them at the same moment could pull it out from under each other.
        """
        return getattr(self.connections, "mydb", None)

    @mydb.setter
    def mydb(self, connection: sqlite3.Connection | None) -> None:
        self.connections.mydb = connection

    def path(self) -> Path:
        if self.file:
            return self.file
        return Path(lc.config["sqlite"]["path"]).expanduser()

    def connect(self) -> bool:
        """! Opens the database, creating it from schema.sql if it is new"""
        try:
            path = self.path()
            if self.file and not path.exists():
                raise FileNotFoundError(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self.mydb = sqlite3.connect(path, isolation_level=None)
            self.mydb.execute("PRAGMA foreign_keys = ON;")
            self.mydb.execute("PRAGMA journal_mode = WAL;")
            self.mydb.executescript(SCHEMA.read_text())
            self.add_missing_columns()
            return True
        except Exception as e:
            self.mydb = None
            logging.error("Error while opening the database: %s", e)
            return False

    def add_missing_columns(self) -> None:
        """! Brings the tables of an older database up to schema.sql"""
        for table, column, declaration in ADDED_COLUMNS:
            columns = self.mydb.execute(f'PRAGMA table_info("{table}");')
            if column not in [row[1] for row in columns]:
                self.mydb.execute(
                    f'ALTER TABLE "{table}" ADD COLUMN '
                    f'"{column}" {declaration};',
                )

    def is_connected(self) -> bool:
        if self.mydb is None:
            return False
        try:
            self.mydb.execute("SELECT 1;")
            return True
        except sqlite3.Error:
            return False

    def cursor(self, dictionary: bool = False) -> sqlite3.Cursor:
        """! A cursor on a live connection

        Reconnects once if the connection went away, which is what every
        method used to do by hand.
        """
        if not self.is_connected():
            if not self.connect():
                logging.error("No connection to DataBase possible")
                raise Exception("No connection to DataBase available")
        self.mydb.row_factory = sqlite3.Row if dictionary else None
        return self.mydb.cursor()

    def checkConnection(self) -> bool:
        if self.is_connected():
            print("Connected to SQLite version ", sqlite3.sqlite_version)
            print("You're using database: ", self.path())
        return self.is_connected()

    def commit(self) -> None:
        # isolation_level=None means autocommit; kept so the call sites that
        # used to commit explicitly still read the same.
        pass

    # ─────────────────────────────── conversion ─────────────────────────────

    def convert(self, res, skinny_bitch=False):
        """! Normalises what SQLite hands back

        Rows become dicts or lists, and the ISO strings that dates are stored
        as become `date` / `datetime` again. `skinny_bitch` unwraps a
        one-element result, which is how the single value getters read.
        """
        if isinstance(res, sqlite3.Row):
            return {k: self.convert(res[k], skinny_bitch) for k in res.keys()}

        if not res:
            return None if res is None or res == [] or res == () else res

        if isinstance(res, dict):
            return {k: self.convert(v, skinny_bitch) for k, v in res.items()}

        if isinstance(res, (tuple, list)):
            res = [self.convert(i, skinny_bitch) for i in res]
            if skinny_bitch and len(res) == 1:
                return res[0]
            return res

        if isinstance(res, str):
            if TIMESTAMP.fullmatch(res):
                return datetime.fromisoformat(res)
            if DATE.fullmatch(res):
                return date.fromisoformat(res)

        return res

    # ──────────────────────────────── members ───────────────────────────────

    def addUser(self, user_id: int, chat_id: int = None):
        cursor = self.cursor()
        try:
            cursor.execute(
                'INSERT INTO "members" ("user_id", "chat_id", "score", '
                '"joined") VALUES (?, ?, ?, ?);',
                (user_id, chat_id, 0, datetime.now()),
            )
        except sqlite3.IntegrityError:
            cursor.execute(
                'UPDATE "members" SET "left" = ?, "chat_id" = ? '
                'WHERE "user_id" = ?;',
                (None, chat_id, user_id),
            )

    def getUsers(self):
        cursor = self.cursor()
        cursor.execute('SELECT * FROM "members";')
        return self.convert(cursor.fetchall())

    def getUserKey(self, user_id):
        cursor = self.cursor()
        cursor.execute(
            'SELECT "key" FROM "members" WHERE "user_id" = ?;',
            (user_id,),
        )
        return self.convert(cursor.fetchone(), True)

    def removeUser(self, user_id: int):
        cursor = self.cursor()
        cursor.execute(
            'UPDATE "members" SET "left" = ? WHERE "user_id" = ?;',
            (datetime.now(), user_id),
        )

    # ─────────────────────────────── locations ──────────────────────────────

    def addLocation(
        self,
        place_id: str,
        name: str,
        added_by: int | None = None,
    ) -> LeistungsReturnCodes:
        """! @param added_by The telegram user who suggested it"""
        info = self.google.getPlaceInfo(place_id)
        cursor = self.cursor()
        retry = True
        orig_name = name
        cnt = 1
        res = LeistungsReturnCodes.OK
        while retry:
            try:
                cursor.execute(
                    'INSERT INTO "locations" ("name", "google-place-id", '
                    '"lat", "lng", "address", "phone", "url", '
                    '"added_by", "added_at") '
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                    (
                        name,
                        place_id,
                        info.get("geometry", {})
                        .get("location", {})
                        .get("lat", None),
                        info.get("geometry", {})
                        .get("location", {})
                        .get("lng", None),
                        info.get("formatted_address", None),
                        info.get("international_phone_number", None),
                        info.get("url", None),
                        added_by,
                        datetime.now(),
                    ),
                )
                retry = False
            except sqlite3.IntegrityError:
                location = self.getLocationInfo(name)
                if location and location.get("google-place-id") == place_id:
                    retry = False
                    res = LeistungsReturnCodes.DB_DUPLICATE
                else:
                    cnt += 1
                    name = orig_name + str(cnt)
        return res

    def removeLocation(self, key):
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            # the votes refer to it, so they have to go first
            cursor.execute(
                'DELETE FROM "location_votes" WHERE "location" = ?;',
                (key,),
            )
            cursor.execute('DELETE FROM "locations" WHERE "key" = ?;', (key,))

    def getAllLocations(self):
        cursor = self.cursor()
        cursor.execute('SELECT "name" FROM "locations";')
        return self.convert(cursor.fetchall())

    def getLocationKey(self, location_name):
        cursor = self.cursor()
        cursor.execute(
            'SELECT "key" FROM "locations" WHERE "name" = ?;',
            (location_name,),
        )
        return self.convert(cursor.fetchone(), True)

    def getLocationName(self, location_key):
        cursor = self.cursor()
        cursor.execute(
            'SELECT "name" FROM "locations" WHERE "key" = ?;',
            (location_key,),
        )
        return self.convert(cursor.fetchone(), True)

    def getVisitedLocations(self):
        cursor = self.cursor()
        cursor.execute(
            f'SELECT "name", "key" FROM "locations" WHERE {VISITED};',
        )
        return self.convert(cursor.fetchall())

    def getVirgineLocations(self):
        cursor = self.cursor()
        cursor.execute(
            f'SELECT "name", "key" FROM "locations" WHERE NOT {VISITED} '
            'AND "closed_down" = 0 '
            'ORDER BY "name" DESC;',
        )
        return self.convert(cursor.fetchall())

    def getLocationInfo(self, location_name):
        return self.getLocationInfoByKey(self.getLocationKey(location_name))

    def getLocationInfoByKey(self, key: int):
        cursor = self.cursor(dictionary=True)
        cursor.execute('SELECT * FROM "locations" WHERE "key" = ?;', (key,))
        info = self.convert(cursor.fetchone(), True)
        if info:
            # the column of that name is what older versions wrote
            info["visited"] = cursor.execute(
                f'SELECT {VISITED} FROM "locations" WHERE "key" = ?;',
                (key,),
            ).fetchone()[0]
        return info

    def getLocations(self) -> list[dict]:
        """! Every location, visited or not"""
        cursor = self.cursor(dictionary=True)
        cursor.execute('SELECT * FROM "locations" ORDER BY "name";')
        return self.convert(cursor.fetchall()) or []

    def setLocationClosedDown(self, key: int, closed_down: bool) -> None:
        """! Whether a location is out of business

        Marked rather than removed: the history points at the ones that
        were visited, and google has been wrong before.
        """
        self.cursor().execute(
            'UPDATE "locations" SET "closed_down" = ? WHERE "key" = ?;',
            (int(closed_down), key),
        )

    # ──────────────────────────────── ratings ───────────────────────────────

    def rateLocation(self, location_name, user_id, rating):
        self.rateLocationKey(
            self.getLocationKey(location_name),
            user_id,
            rating,
        )

    def rateLocationKey(self, location_key, user_id, rating):
        cursor = self.cursor()
        cursor.execute(
            'INSERT INTO "location_rating" ("location", "member", "rating") '
            "VALUES (?, ?, ?);",
            (location_key, self.getUserKey(user_id), rating),
        )
        self.announce_rating(location_key)

    def announce_rating(self, location_key: int) -> None:
        """! The rating is part of what a listener says about a leistungstag"""
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "leistungstag" WHERE "location" = ?;',
            (location_key,),
        )
        for leistungstag in self.convert(cursor.fetchall()) or []:
            self.announce(Change.UPDATED, leistungstag)

    def rateByCriteria(
        self,
        location_key: int,
        user_id: int,
        ratings: dict[str, int],
    ) -> None:
        """! Rates a location by several criteria, and overall by their mean

        Raises `sqlite3.IntegrityError` for somebody who has rated it.
        """
        cursor = self.cursor()
        member = self.getUserKey(user_id)
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            cursor.execute(
                'INSERT INTO "location_rating" '
                '("location", "member", "rating") VALUES (?, ?, ?);',
                (
                    location_key,
                    member,
                    sum(ratings.values()) / len(ratings),
                ),
            )
            cursor.executemany(
                'INSERT INTO "criterion_rating" '
                '("location", "member", "criterion", "rating") '
                "VALUES (?, ?, ?, ?);",
                [
                    (location_key, member, criterion, rating)
                    for criterion, rating in ratings.items()
                ],
            )
        self.announce_rating(location_key)

    def hasRated(self, location_key: int, user_id: int) -> bool:
        row = self.cursor().execute(
            'SELECT 1 FROM "location_rating" '
            'WHERE "location" = ? AND "member" = ?;',
            (location_key, self.getUserKey(user_id)),
        )
        return row.fetchone() is not None

    def getCriteriaRatings(
        self,
        location_key: int,
    ) -> dict[str, tuple[float, int]]:
        """! The average of each criterion, and how many people rated it"""
        rows = self.cursor().execute(
            'SELECT "criterion", AVG("rating"), COUNT(*) '
            'FROM "criterion_rating" WHERE "location" = ? '
            'GROUP BY "criterion";',
            (location_key,),
        )
        return {name: (average, count) for name, average, count in rows}

    def getLocationRating(self, location_key: int) -> tuple[float, int]:
        """! The average rating of a location and how many people gave one

        Capped, because /rate_location used to take as many moons as
        somebody cared to type.
        """
        cursor = self.cursor()
        cursor.execute(
            'SELECT AVG(MIN("rating", 5)), COUNT(*) FROM "location_rating" '
            'WHERE "location" = ?;',
            (location_key,),
        )
        average, count = cursor.fetchone()
        return average or 0, count

    def getAvgLocationRating(self, location_name):
        cursor = self.cursor()
        cursor.execute(
            'SELECT AVG(MIN("rating", 5)) FROM "location_rating" '
            'WHERE "location" = ?;',
            (self.getLocationKey(location_name),),
        )
        res = self.convert(cursor.fetchall(), skinny_bitch=True)
        return res if res else 0

    def getUserLocationRating(self, location_name, user_id):
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT "rating" FROM "location_rating" '
            'WHERE "location" = ? AND "member" = ?;',
            (self.getLocationKey(location_name), self.getUserKey(user_id)),
        )
        return self.convert(cursor.fetchone(), True)

    def getAvgUserLocationRating(self, user_id):
        cursor = self.cursor()
        cursor.execute(
            'SELECT AVG("rating") FROM "location_rating" WHERE "member" = ?;',
            (self.getUserKey(user_id),),
        )
        return self.convert(cursor.fetchall())

    # ────────────────────────────── leistungstag ────────────────────────────

    def addLeistungsTag(
        self,
        date: datetime,
        location_name: str,
        poll_id: int,
        venue_id: int,
        type: int,
        telegram_poll_id: str = None,
    ) -> int:
        """! Writes a leistungstag down

        @param poll_id The id of the message the poll is in
        @param telegram_poll_id The id of the poll itself, which is how
               `recordVote` finds the leistungstag a vote belongs to

        @returns The key of the new row, which is what the listeners are
                 told about and what a caller would otherwise have to look
                 up by poll id
        """
        cursor = self.cursor()
        cursor.execute(
            'INSERT INTO "leistungstag" ("location", "date", "poll_id", '
            '"venue_id", "type", "telegram_poll_id") '
            "VALUES (?, ?, ?, ?, ?, ?);",
            (
                self.getLocationKey(location_name),
                date.date() if isinstance(date, datetime) else date,
                poll_id,
                venue_id,
                int(type),
                telegram_poll_id,
            ),
        )
        key = cursor.lastrowid
        self.announce(Change.CREATED, self.getLeistungstag(key))
        return key

    def getLeistungstag(self, key: int):
        cursor = self.cursor(dictionary=True)
        cursor.execute('SELECT * FROM "leistungstag" WHERE "key" = ?;', (key,))
        return self.convert(cursor.fetchone(), True)

    def getLeistungstageByDate(self, date: date):
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "leistungstag" WHERE DATE("date") = ?;',
            (date,),
        )
        return self.convert(cursor.fetchall())

    def getLeistungsTagKeyPollId(self, poll_id: int):
        cursor = self.cursor()
        cursor.execute(
            'SELECT "key" FROM "leistungstag" WHERE "poll_id" = ?;',
            (poll_id,),
        )
        return self.convert(cursor.fetchone(), True)

    def getOpenLeistungsTag(self, type: int = None):
        return self.getLeistungsTags(type, LeistungsTagState.OPEN)

    def getClosedLeistungsTag(self, type: int = None):
        return self.getLeistungsTags(type, LeistungsTagState.CLOSED)

    def closeLeistungstag(self, leistungstag_key: int):
        cursor = self.cursor()
        cursor.execute(
            'UPDATE "leistungstag" SET "closed" = 1 WHERE "key" = ?;',
            (leistungstag_key,),
        )
        self.announce(Change.UPDATED, self.getLeistungstag(leistungstag_key))

    def removeLeistungstag(self, key: int):
        # read before the delete: the listeners are told which leistungstag
        # is gone, and afterwards there is nothing left to tell them about
        leistungstag = self.getLeistungstag(key)
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            # the votes refer to it, so they have to go first
            cursor.execute(
                'DELETE FROM "participants" WHERE "event" = ?;',
                (key,),
            )
            cursor.execute(
                'DELETE FROM "leistungstag_photos" WHERE "leistungstag" = ?;',
                (key,),
            )
            # these were said anyway
            cursor.execute(
                'UPDATE "quotes" SET "leistungstag" = NULL '
                'WHERE "leistungstag" = ?;',
                (key,),
            )
            cursor.execute(
                'DELETE FROM "leistungstag" WHERE "key" = ?;',
                (key,),
            )
        self.announce(Change.REMOVED, leistungstag)

    def getHistory(self, type: int = None, limit: int = 100):
        cursor = self.cursor(dictionary=True)
        where = 'WHERE "type" = ?' if type else ""
        values = (int(type), int(limit)) if type else (int(limit),)
        cursor.execute(
            f'SELECT * FROM (SELECT * FROM "leistungstag" {where} '
            'ORDER BY "date" DESC LIMIT ?) ORDER BY "date";',
            values,
        )
        return self.convert(cursor.fetchall())

    def getHistoryCount(self, type: int = None):
        cursor = self.cursor()
        if type:
            cursor.execute(
                'SELECT COUNT(*) FROM "leistungstag" WHERE "type" = ?;',
                (int(type),),
            )
        else:
            cursor.execute('SELECT COUNT(*) FROM "leistungstag";')
        return self.convert(cursor.fetchone(), True)

    def getLatest(self, type: int = None, state=LeistungsTagState.NONE):
        results = self.getLeistungsTags(type, state, max_results=1)
        return results[0] if results else None

    def getLeistungsTags(
        self,
        type: int = None,
        state=LeistungsTagState.NONE,
        max_results: int = 0,
        before: datetime = None,
    ):
        conditions = []
        values: tuple = ()

        if before:
            conditions.append('"date" <= ?')
            values += (before,)
        if type:
            conditions.append('"type" = ?')
            values += (int(type),)
        if state != LeistungsTagState.NONE:
            conditions.append('"closed" = ?')
            values += (int(state == LeistungsTagState.CLOSED),)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        limit = ""
        if max_results > 0:
            limit = "LIMIT ?"
            values += (max_results,)

        cursor = self.cursor(dictionary=True)
        cursor.execute(
            f'SELECT * FROM "leistungstag" {where} ORDER BY "date" DESC '
            f"{limit};",
            values,
        )
        return self.convert(cursor.fetchall())

    def getMostRecentLeistungstag(self) -> dict:
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "leistungstag" ORDER BY "date" DESC LIMIT 1;',
        )
        return self.convert(cursor.fetchone(), True)

    def getLeistungstagNumber(self, leistungstag: dict) -> int:
        """! The how manieth of its type it is"""
        return (
            self.cursor()
            .execute(
                'SELECT COUNT(*) FROM "leistungstag" WHERE "type" = ? '
                'AND ("date", "key") <= (?, ?);',
                (
                    leistungstag["type"],
                    leistungstag["date"],
                    leistungstag["key"],
                ),
            )
            .fetchone()[0]
        )

    def getLeistungstagByNumber(self, number: int) -> dict | None:
        cursor = self.cursor(dictionary=True)
        cursor.execute(
            'SELECT * FROM "leistungs_view" WHERE "number" = ?;',
            (number,),
        )
        return self.convert(cursor.fetchone(), True)

    def switchLeistungstagLocation(
        self,
        lt_id: int,
        old_location_id: int,
        new_location_id: int,
    ) -> None:
        cursor = self.cursor()
        cursor.execute(
            # the table was booked at the other place
            'UPDATE "leistungstag" SET "location" = ?, "reserved" = 0 '
            'WHERE "key" = ?;',
            (new_location_id, lt_id),
        )
        self.announce(Change.UPDATED, self.getLeistungstag(lt_id))

    # ────────────────────────────── participants ────────────────────────────

    def getParticipants(self, leistungstag_key: int):
        """! The members who said they are coming, or who did come"""
        cursor = self.cursor()
        cursor.execute(
            'SELECT "member" FROM "participants" "p" '
            f'WHERE "event" = ? AND {CAME};',
            (leistungstag_key,),
        )
        return self.convert(cursor.fetchall())

    def getLatestParticipants(self, type=None):
        latest = self.getLatest(type)
        return self.getParticipants(latest["key"]) if latest else None

    def recordVote(
        self,
        telegram_poll_id: str,
        user_id: int,
        name: str,
        coming: bool | None,
    ) -> bool:
        """! Writes down what somebody answered, replacing what they said before

        Somebody who votes is a member from then on. `addUser` is not used
        for that on purpose: it would overwrite the private chat id that
        /rate_location stored.

        @param telegram_poll_id The id of the poll, not of its message
        @param coming Whether they are coming, `None` for a retracted vote

        @returns Whether the poll belongs to a leistungstag. The preview of
                 one does not, and neither does one that has been purged.
        """
        cursor = self.cursor()
        with self.mydb:
            cursor.execute("BEGIN IMMEDIATE;")
            event = cursor.execute(
                'SELECT "key" FROM "leistungstag" '
                'WHERE "telegram_poll_id" = ?;',
                (telegram_poll_id,),
            ).fetchone()
            if event is None:
                return False
            member = self.rememberMember(user_id, name)
            cursor.execute(
                'DELETE FROM "participants" '
                'WHERE "event" = ? AND "member" = ?;',
                (event[0], member),
            )
            if coming is not None:
                cursor.execute(
                    'INSERT INTO "participants" ("member", "event", "coming") '
                    "VALUES (?, ?, ?);",
                    (member, event[0], int(coming)),
                )
        return True

    # ──────────────────────────────── backup ────────────────────────────────

    def getTables(self) -> tuple[list[str], list[str]]:
        """! Base table names and view names, each sorted by name"""
        cursor = self.cursor()
        cursor.execute(
            "SELECT name, type FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name;",
        )
        tables = []
        views = []
        for name, kind in cursor.fetchall():
            (views if kind == "view" else tables).append(name)
        return tables, views

    def dump(self) -> str:
        """! The whole database as a SQL script

        `iterdump` walks structure and contents in an order that replays into
        an empty database, so unlike the MariaDB version there is nothing to
        assemble by hand and no privilege that can make it incomplete.

        @returns The dump as a single SQL script
        """
        if not self.is_connected():
            if not self.connect():
                raise Exception("No connection to DataBase available")

        lines = [
            "-- LeistungsBot database dump",
            f"-- created {datetime.now().isoformat(timespec='seconds')}",
            f"-- sqlite {sqlite3.sqlite_version}",
            "",
        ]
        lines += list(self.mydb.iterdump())
        lines.append("")
        return "\n".join(lines)

    def snapshot(self, target: Path) -> Path:
        """! Writes a consistent copy of the database to `target`

        `VACUUM INTO` takes the copy inside a transaction, so it is safe to
        run while the bot is working, and the result is a plain database file
        that can be opened directly.

        @param target Where to write the copy, must not exist yet

        @returns The path that was written
        """
        if not self.is_connected():
            if not self.connect():
                raise Exception("No connection to DataBase available")

        target = Path(target)
        target.unlink(missing_ok=True)
        self.mydb.execute("VACUUM INTO ?;", (str(target),))
        return target


if __name__ == "__main__":
    logging.basicConfig(filename="myapp.log", level=logging.DEBUG)
    db = LeistungsDB()
    db.checkConnection()
    print(db.getOpenLeistungsTag())
