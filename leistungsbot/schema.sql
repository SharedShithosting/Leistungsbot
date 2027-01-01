-- LeistungsBot schema.
--
-- Translated from the MariaDB schema this bot used until the move to SQLite:
--   int/bigint/smallint -> INTEGER      bit(1)      -> INTEGER, 0 or 1
--   varchar/text        -> TEXT         double(9,6) -> REAL
--   date                -> DATE         datetime    -> TIMESTAMP
--
-- DATE and TIMESTAMP are not SQLite storage classes; they are declared for
-- documentation and read back as `datetime.date` / `datetime.datetime` by
-- LeistungsDB.convert. Identifiers stay quoted because `key`, `left` and
-- `google-place-id` are either keywords or contain a hyphen.
--
-- `IF NOT EXISTS` leaves a table that is already there alone, so a column
-- added to one of these also has to go into ADDED_COLUMNS in
-- leistungs_db.py. For the same reason nothing else in this file may refer
-- to such a column: on an old database it does not exist yet at this point.

CREATE TABLE IF NOT EXISTS "locations" (
  "key"             INTEGER PRIMARY KEY AUTOINCREMENT,
  "name"            TEXT    NOT NULL UNIQUE,
  "google-place-id" TEXT    NOT NULL,
  -- unused since #58, LeistungsDB asks the leistungstage instead
  "visited"         INTEGER NOT NULL DEFAULT 0,
  "address"         TEXT    NOT NULL,
  "phone"           TEXT,
  "url"             TEXT    NOT NULL,
  "lng"             REAL    NOT NULL,
  "lat"             REAL    NOT NULL,
  -- out of business, according to google
  "closed_down"     INTEGER NOT NULL DEFAULT 0,
  -- who put it on the list, a telegram user id, and when
  "added_by"        INTEGER,
  "added_at"        TIMESTAMP
);

CREATE TABLE IF NOT EXISTS "members" (
  "key"     INTEGER   PRIMARY KEY AUTOINCREMENT,
  "user_id" INTEGER   NOT NULL UNIQUE,
  "chat_id" INTEGER   UNIQUE,
  "score"   INTEGER   NOT NULL DEFAULT 0,
  "joined"  TIMESTAMP NOT NULL,
  "left"    TIMESTAMP,
  "name"    TEXT,
  "last_seen" TIMESTAMP
);

-- Where an owner has decided about somebody's admin rights. Everybody else
-- has them if they are an admin of the leistungschat.
CREATE TABLE IF NOT EXISTS "access" (
  "user_id" INTEGER PRIMARY KEY,
  "admin"   INTEGER NOT NULL
);

-- The groups and channels the bot has been added to. `allowed` is what an
-- owner has decided, NULL if nobody has.
CREATE TABLE IF NOT EXISTS "chats" (
  "chat_id" INTEGER   PRIMARY KEY,
  "title"   TEXT      NOT NULL,
  "present" INTEGER   NOT NULL,
  "allowed" INTEGER,
  "updated" TIMESTAMP NOT NULL
);

-- `poll_id` is the id of the *message* the poll sits in, `telegram_poll_id`
-- the id of the poll itself. A vote only carries the latter.
CREATE TABLE IF NOT EXISTS "leistungstag" (
  "key"      INTEGER PRIMARY KEY AUTOINCREMENT,
  "location" INTEGER NOT NULL REFERENCES "locations" ("key"),
  "date"     DATE    NOT NULL,
  "poll_id"  INTEGER NOT NULL,
  "venue_id" INTEGER NOT NULL,
  "type"     INTEGER NOT NULL,
  "closed"   INTEGER NOT NULL DEFAULT 0,
  "telegram_poll_id" TEXT,
  -- whether somebody has called the place
  "reserved" INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS "leistungstag_location"
  ON "leistungstag" ("location");

-- Who wants to go to a location on the list
CREATE TABLE IF NOT EXISTS "location_votes" (
  "location" INTEGER NOT NULL REFERENCES "locations" ("key"),
  "member"   INTEGER NOT NULL REFERENCES "members" ("key"),
  PRIMARY KEY ("location", "member")
);

-- The poll about where the Jahresleistungstag goes. Not a leistungstag: it
-- has no location and no date, those are what it is for.
CREATE TABLE IF NOT EXISTS "nominations" (
  "key"     INTEGER   PRIMARY KEY AUTOINCREMENT,
  "year"    INTEGER   NOT NULL,
  "poll_id" INTEGER   NOT NULL,
  "created" TIMESTAMP NOT NULL,
  "closed"  INTEGER   NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS "nomination_options" (
  "nomination" INTEGER NOT NULL REFERENCES "nominations" ("key"),
  "position"   INTEGER NOT NULL,
  "location"   INTEGER NOT NULL REFERENCES "locations" ("key"),
  -- known once the poll is closed
  "votes"      INTEGER,
  PRIMARY KEY ("nomination", "position")
);

CREATE TABLE IF NOT EXISTS "location_rating" (
  "key"      INTEGER PRIMARY KEY AUTOINCREMENT,
  "location" INTEGER NOT NULL REFERENCES "locations" ("key"),
  "member"   INTEGER NOT NULL REFERENCES "members" ("key"),
  "rating"   INTEGER NOT NULL,
  UNIQUE ("location", "member")
);

CREATE INDEX IF NOT EXISTS "location_rating_member"
  ON "location_rating" ("member");

-- What the "rating" of a member in `location_rating` is the mean of. Nothing
-- in here for the ratings from before there were criteria.
CREATE TABLE IF NOT EXISTS "criterion_rating" (
  "location"  INTEGER NOT NULL REFERENCES "locations" ("key"),
  "member"    INTEGER NOT NULL REFERENCES "members" ("key"),
  "criterion" TEXT    NOT NULL,
  "rating"    INTEGER NOT NULL,
  PRIMARY KEY ("location", "member", "criterion")
);

-- One row per member who answered the poll, whatever the answer was: no row
-- means "has not voted", which is not the same as "said no".
CREATE TABLE IF NOT EXISTS "participants" (
  "key"    INTEGER PRIMARY KEY AUTOINCREMENT,
  "member" INTEGER NOT NULL REFERENCES "members" ("key"),
  "event"  INTEGER NOT NULL REFERENCES "leistungstag" ("key"),
  "coming" INTEGER NOT NULL DEFAULT 1,
  -- what an admin said afterwards, if one did: 0 for a no-show, 1 for
  -- somebody who came without saying so
  "attended" INTEGER
);

CREATE INDEX IF NOT EXISTS "participants_member"
  ON "participants" ("member");
CREATE INDEX IF NOT EXISTS "participants_event"
  ON "participants" ("event");

-- "role" is a leistungsbot.verein.Role. Nobody is overwritten, so this also
-- says who it used to be.
CREATE TABLE IF NOT EXISTS "roles" (
  "key"    INTEGER PRIMARY KEY AUTOINCREMENT,
  "member" INTEGER NOT NULL REFERENCES "members" ("key"),
  "role"   INTEGER NOT NULL,
  "since"  DATE    NOT NULL,
  "until"  DATE
);

-- People who want to become a member. They only get a row in `members` once
-- they are in the leistungschat. "status" is a
-- leistungsbot.db_applications.Status.
CREATE TABLE IF NOT EXISTS "applications" (
  "key"      INTEGER   PRIMARY KEY AUTOINCREMENT,
  "user_id"  INTEGER   NOT NULL,
  "name"     TEXT      NOT NULL,
  "username" TEXT,
  "text"     TEXT      NOT NULL,
  "status"   TEXT      NOT NULL,
  "created"  TIMESTAMP NOT NULL,
  "decided"  TIMESTAMP,
  -- whether an earlier ban is out of the way. A later one is there to stay.
  "ban_lifted" INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS "applications_open"
  ON "applications" ("user_id") WHERE "status" = 'open';

CREATE TABLE IF NOT EXISTS "application_votes" (
  "application" INTEGER   NOT NULL REFERENCES "applications" ("key"),
  -- the admin, who need not be in `members`
  "user_id"     INTEGER   NOT NULL,
  "name"        TEXT      NOT NULL,
  "approve"     INTEGER   NOT NULL,
  "at"          TIMESTAMP NOT NULL,
  PRIMARY KEY ("application", "user_id")
);

-- What somebody said in the leistungschat. The author is not a reference to
-- `members`: being quoted does not make anybody one.
CREATE TABLE IF NOT EXISTS "quotes" (
  "key"          INTEGER   PRIMARY KEY AUTOINCREMENT,
  -- NULL for the group itself and for channels
  "user_id"      INTEGER,
  "name"         TEXT      NOT NULL,
  "text"         TEXT      NOT NULL,
  "message_id"   INTEGER   NOT NULL UNIQUE,
  "said"         TIMESTAMP NOT NULL,
  -- a telegram user id
  "saved_by"     INTEGER   NOT NULL,
  "saved_at"     TIMESTAMP NOT NULL,
  "leistungstag" INTEGER REFERENCES "leistungstag" ("key")
);

-- Only what telegram needs to send a photo again. The photos themselves stay
-- out of the database, which is sent around as a backup every week.
CREATE TABLE IF NOT EXISTS "leistungstag_photos" (
  "key"            INTEGER   PRIMARY KEY AUTOINCREMENT,
  "leistungstag"   INTEGER   NOT NULL REFERENCES "leistungstag" ("key"),
  -- 'gruppe', 'unterschrift' or 'album'
  "kind"           TEXT      NOT NULL,
  "file_id"        TEXT      NOT NULL,
  "file_unique_id" TEXT      NOT NULL,
  -- sent as a file rather than as a photo, telegram tells them apart
  "document"       INTEGER   NOT NULL DEFAULT 0,
  -- a telegram user id, NULL for an anonymous admin
  "sender"         INTEGER,
  "sent_at"        TIMESTAMP NOT NULL,
  -- the message in the leistungschat, for what is in the album
  "message_id"     INTEGER,
  UNIQUE ("leistungstag", "file_unique_id")
);

-- Membership fees. Several rows for somebody who pays in parts.
CREATE TABLE IF NOT EXISTS "payments" (
  "key"         INTEGER   PRIMARY KEY AUTOINCREMENT,
  "member"      INTEGER   NOT NULL REFERENCES "members" ("key"),
  -- the year it is for, not the one it was paid in
  "period"      INTEGER   NOT NULL,
  -- in cents
  "amount"      INTEGER   NOT NULL,
  "paid_at"     TIMESTAMP NOT NULL,
  -- a telegram user id
  "recorded_by" INTEGER   NOT NULL,
  -- the button, as chat:message:member. It counts once, however often it is
  -- pressed. NULL for a payment without one.
  "button"      TEXT      UNIQUE
);

-- No foreign keys, on purpose: an entry outlives what it is about.
CREATE TABLE IF NOT EXISTS "admin_log" (
  "key"          INTEGER   PRIMARY KEY AUTOINCREMENT,
  "at"           TIMESTAMP NOT NULL,
  -- NULL for the scheduler
  "user_id"      INTEGER,
  "name"         TEXT,
  "action"       TEXT      NOT NULL,
  "leistungstag" INTEGER,
  -- json
  "details"      TEXT      NOT NULL
);

-- `row_number() over (...)` needs SQLite 3.25, which every supported python
-- ships. MariaDB's timestamp(date, time) becomes datetime() over the
-- concatenated strings.

CREATE VIEW IF NOT EXISTS "events" AS
SELECT
  datetime("leistungstag"."date" || ' 19:00:00') AS "start",
  datetime("leistungstag"."date" || ' 22:00:00') AS "end",
  "leistungstag"."type"                          AS "type",
  "leistungstag"."closed"                        AS "closed",
  "leistungstag"."location"                      AS "location"
FROM "leistungstag"
JOIN "locations" "l" ON "leistungstag"."location" = "l"."key";

CREATE VIEW IF NOT EXISTS "leistungs_view" AS
SELECT
  row_number() OVER (ORDER BY "date") AS "number",
  "key", "location", "date", "poll_id", "venue_id", "type", "closed"
FROM "leistungstag"
WHERE "type" = 1;

CREATE VIEW IF NOT EXISTS "konkurrenz_view" AS
SELECT
  row_number() OVER (ORDER BY "date") AS "number",
  "key", "location", "date", "poll_id", "venue_id", "type", "closed"
FROM "leistungstag"
WHERE "type" = 2;

CREATE VIEW IF NOT EXISTS "zusatz_view" AS
SELECT
  row_number() OVER (ORDER BY "date") AS "number",
  "key", "location", "date", "poll_id", "venue_id", "type", "closed"
FROM "leistungstag"
WHERE "type" = 3;
