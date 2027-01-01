# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The leistungstage, as entries in a calendar.

Nothing in here knows about google. `Calendar` is the three calls a backend
has to answer, `CalendarEvent` is what they are handed, and `CalendarSync`
turns a row of the `leistungstag` table into one of those events and keeps
the calendar in step with the database. The google implementation lives in
`leistungsbot.google_calendar`, and swapping it for a caldav one is a new
`Calendar` plus a line in `from_config`.

An event is identified by a uid the *bot* picks, derived from the
leistungstag key, rather than by an id the backend hands back. That way
nothing has to be stored alongside the leistungstag: an update or a delete
knows the uid from the key alone. See `event_uid` for what the string may
look like.
"""

from __future__ import annotations

import logging
import os
import threading
from abc import ABC
from abc import abstractmethod
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import time
from datetime import timedelta

# `time` is datetime's, the one above - so the sleep is imported by name
from time import sleep

from leistungsbot import leistungs_config as lc
from leistungsbot.leistungs_db import Change
from leistungsbot.rows import Leistungstag
from leistungsbot.rows import Location

#: When a leistungstag starts and how long it lasts. The same evening the
#: `events` view in schema.sql describes, kept in one place on purpose:
#: the view is what a calendar *export* would use, this is what the live
#: sync uses, and the two disagreeing would be a bug nobody notices.
EVENT_START = time(19, 0)
EVENT_DURATION = timedelta(hours=3)

#: `leistungstag.type`, spelled the way the poll question spells it. Keyed
#: by the int rather than by `BotHelper.LeistungsTyp`, which would import
#: the bot into a module the bot imports.
TITLES = {
    1: "Leistungstag",
    2: "Konkurrenz Leistungstag",
    3: "Leistungstag Zusatztermin",
    4: "Jahresleistungstag",
}

DEFAULT_TITLE = "Leistungstag"
DEFAULT_TIMEZONE = "Europe/Vienna"

#: Seconds between two entries of the startup pass. Google does not
#: publish the per calendar write limit as a number, it just starts
#: answering `403 Rate Limit Exceeded` - so this is slow enough to stay
#: under it and fast enough that a long history is still done in a minute
#: or two, in a thread nobody is waiting on.
BACKFILL_PAUSE = 0.5

#: Failures in a row before the startup pass leaves the rest for the next
#: start. A calendar that says no five times running is rate limited or
#: gone, and continuing to ask is what made it say no.
BACKFILL_GIVE_UP = 5


def default_timezone() -> str:
    """! The zone to put on an event when the configuration names none

    `TZ` first: a container is told what its local time is, and that is the
    zone the group meets in. Falls back to where the group actually meets.
    """
    return os.environ.get("TZ") or DEFAULT_TIMEZONE


def event_uid(leistungstag_key: int) -> str:
    """! The calendar's id for the leistungstag with `leistungstag_key`

    Lower case letters and digits only, no separator. Google requires ids to
    be base32hex - the characters `a` to `v` and `0` to `9`, at least five
    of them - and an id a backend rejects is worse than an ugly one. Every
    letter in "leistungstag" is within that range.
    """
    return f"leistungstag{leistungstag_key}"


@dataclass
class CalendarEvent:
    """! One entry in a calendar, in the terms every backend has

    `start` and `end` are naive: the wall clock time in `timezone`, which is
    how a leistungstag is agreed on ("Dienstag um sieben") and what the
    database stores.
    """

    uid: str
    summary: str
    start: datetime
    end: datetime
    location: str = ""
    description: str = ""
    timezone: str = DEFAULT_TIMEZONE
    #: Free form, for backends that can carry more than the fields above
    extra: dict = field(default_factory=dict)


class Calendar(ABC):
    """! What a calendar backend has to be able to do

    Three calls, all of them by uid, and all of them expected to be
    idempotent: the sync repeats itself whenever the database is written,
    and a leistungstag that is already in the calendar has to survive being
    added again.
    """

    @abstractmethod
    def add_event(self, event: CalendarEvent) -> None:
        """! Puts `event` into the calendar"""

    @abstractmethod
    def update_event(self, event: CalendarEvent) -> None:
        """! Brings the entry with `event.uid` up to date"""

    @abstractmethod
    def remove_event(self, uid: str) -> None:
        """! Takes the entry with `uid` out of the calendar

        An entry that is not there is not an error - the leistungstag it
        belonged to is gone either way.
        """

    def existing_events(self) -> dict[str, CalendarEvent]:
        """! Everything the calendar currently holds, by uid

        So that the startup pass can ask once what is already there
        instead of writing every leistungstag to find out. A backend that
        cannot answer this cheaply may leave it - an empty answer means
        "no idea", and the pass falls back to writing.
        """
        return {}


class CalendarSync:
    """! Keeps a `Calendar` in step with the `leistungstag` table

    Subscribed to `LeistungsDB`, so a leistungstag that is created, closed,
    moved or purged reaches the calendar without any handler having to
    remember to say so.

    Never raises. A calendar that is unreachable, misconfigured or simply
    slow must not take the bot down with it: the database write has already
    happened by the time this runs, and the poll in the chat is what the
    group actually goes by.
    """

    def __init__(self, calendar: Calendar, db, timezone: str = None) -> None:
        self.calendar = calendar
        self.db = db
        self.timezone = timezone or default_timezone()
        #: Held from reading the database until the calendar has the result.
        #: Handlers run on several threads, and without it the slower of two
        #: writes to the same entry wins, whichever is newer. The google
        #: client is not made for two threads at once either.
        self.lock = threading.Lock()

    def on_change(self, change: Change, leistungstag: Leistungstag) -> None:
        """! Reacts to one write to the `leistungstag` table

        @param change What happened to it
        @param leistungstag The row, as it is after the write - and as it
               was just before it, for a row that has been deleted
        """
        try:
            with self.lock:
                if change is Change.REMOVED:
                    self.calendar.remove_event(event_uid(leistungstag.key))
                    return
                # as it is by now, which after waiting for the lock may not
                # be what was announced
                leistungstag = self.db.getLeistungstag(leistungstag.key)
                if leistungstag is None:
                    return
                if change is Change.CREATED:
                    self.calendar.add_event(self.event_for(leistungstag))
                else:
                    self.calendar.update_event(self.event_for(leistungstag))
        except Exception:
            logging.exception(
                "calendar: %s of leistungstag %s failed",
                change.name.lower(),
                leistungstag.key,
            )

    def backfill(self) -> int:
        """! Brings the calendar in line with the whole database

        @returns How many entries had to be written

        For the leistungstage that already existed when the calendar was
        configured: they were never announced, so nothing else would ever
        put them there. Oldest first, so a calendar that is being filled
        for the first time fills in the order the group lived it.

        It asks the calendar what it already holds, once, and then only
        writes what is missing or says something else. That is the whole
        point: the usual start has nothing to do and costs a single
        request, instead of one write per leistungstag against a quota
        that answers a burst with "Rate Limit Exceeded". A calendar that
        cannot say what it holds answers with nothing, and then everything
        is written - which is what this did before.

        The writes that are left are paced by `BACKFILL_PAUSE`, and
        `BACKFILL_GIVE_UP` refusals in a row end the pass rather than
        queueing the rest of the history behind a calendar that is already
        saying no. What is left over is written at the next start.

        One entry that cannot be written does not stop the rest - a single
        purged location would otherwise cost the whole history.
        """
        leistungstage = self.db.getLeistungsTags() or []
        if not leistungstage:
            return 0

        existing = self.existing_events()
        done = 0
        failed = 0
        in_a_row = 0
        written = 0
        # getLeistungsTags hands them back newest first
        for leistungstag in reversed(leistungstage):
            event = self.event_for(leistungstag)
            if existing.get(event.uid) == event:
                continue
            if written:
                sleep(BACKFILL_PAUSE)
            written += 1
            try:
                with self.lock:
                    # it may have changed since the pass began
                    leistungstag = self.db.getLeistungstag(
                        leistungstag.key,
                    )
                    if leistungstag is None:
                        continue
                    # update rather than add: an entry that is only out of
                    # date is the common case, and asking for it to be
                    # created first would spend a request on being told it
                    # exists
                    self.calendar.update_event(self.event_for(leistungstag))
                done += 1
                in_a_row = 0
            except Exception:
                failed += 1
                in_a_row += 1
                logging.exception(
                    "calendar: could not sync %s",
                    event.uid,
                )
                if in_a_row >= BACKFILL_GIVE_UP:
                    logging.error(
                        "calendar: %s in a row failed, leaving the rest to "
                        "the next start",
                        in_a_row,
                    )
                    break
        logging.info(
            "calendar: %s of %s leistungstage written, %s failed",
            done,
            len(leistungstage),
            failed,
        )
        return done

    def existing_events(self) -> dict[str, CalendarEvent]:
        """! What the calendar holds, or nothing when it will not say

        Never raises: not knowing means writing everything, which is
        slower but still correct.
        """
        try:
            with self.lock:
                return self.calendar.existing_events()
        except Exception:
            logging.exception(
                "calendar: could not read what is already there, "
                "writing everything",
            )
            return {}

    def event_for(self, leistungstag: Leistungstag) -> CalendarEvent:
        """! The calendar entry a row of the `leistungstag` table describes"""
        info = self.db.getLocationInfoByKey(leistungstag.location)
        start = datetime.combine(leistungstag.date, EVENT_START)
        title = TITLES.get(leistungstag.type, DEFAULT_TITLE)
        name = info.name if info else ""

        return CalendarEvent(
            uid=event_uid(leistungstag.key),
            summary=f"{title}: {name}" if name else title,
            start=start,
            end=start + EVENT_DURATION,
            location=info.address if info else "",
            description=self.description(leistungstag, info),
            timezone=self.timezone,
        )

    def description(
        self,
        leistungstag: Leistungstag,
        info: Location | None,
    ) -> str:
        """! The body of the entry: how to reach the place, and the poll

        The website reads the rating back out of the public calendar to
        rank the locations, so the "Bewertung" line is an interface:
        changing how it is spelled breaks bestenliste.js in leistungs-site.
        """
        lines = [v for v in (info.phone, info.url) if v] if info else []
        average, count = self.db.getLocationRating(leistungstag.location)
        if count:
            voices = "Stimme" if count == 1 else "Stimmen"
            lines.append(f"Bewertung: {average:.2f}/5 ({count} {voices})")
        if not leistungstag.closed:
            lines.append("Die Abstimmung läuft noch.")
        return "\n".join(lines)


def from_config(db) -> CalendarSync | None:
    """! The configured calendar sync, or `None` when there is none

    Absent configuration is the normal case rather than an error: a bot that
    is not supposed to keep a calendar simply does not have the section, and
    every existing deployment is one of those.
    """
    settings = lc.config.get("calendar") if lc.config else None
    if not settings:
        return None

    calendar_id = settings.get("calendar_id")
    credentials = settings.get("credentials")
    if not calendar_id:
        # an empty section is how a deployment says "no calendar, thanks":
        # runtipi hands every field it knows to the container, the ones
        # that were left blank included. Only complain when the rest of the
        # section says somebody meant to configure one.
        if credentials:
            logging.warning("calendar: no calendar_id configured, not syncing")
        return None

    provider = (settings.get("provider") or "google").lower()
    if provider != "google":
        logging.warning("calendar: unknown provider %r, not syncing", provider)
        return None

    # imported here so the google client is only needed by a deployment that
    # actually syncs a calendar
    from leistungsbot.google_calendar import GoogleCalendar

    try:
        calendar = GoogleCalendar(calendar_id, credentials)
    except Exception:
        logging.exception("calendar: could not reach the calendar backend")
        return None

    return CalendarSync(calendar, db, settings.get("timezone"))
