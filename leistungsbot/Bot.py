# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
from __future__ import annotations

import argparse
import functools
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait
from datetime import datetime
from pathlib import Path

import telebot
from telebot import custom_filters
from telebot.storage import StateMemoryStorage
from telegram_bot_calendar import DetailedTelegramCalendar

from leistungsbot import Commands
from leistungsbot import health
from leistungsbot import leistungs_config as lc
from leistungsbot import owners
from leistungsbot.BotHelper import Helper
from leistungsbot.BotScheduler import Scheduler
from leistungsbot.handlers.admin import AdminHandlers
from leistungsbot.handlers.app import AppHandlers
from leistungsbot.handlers.attendance import AttendanceHandlers
from leistungsbot.handlers.beitritt import BeitrittHandlers
from leistungsbot.handlers.bewertung import BewertungHandlers
from leistungsbot.handlers.callbacks import CallbackHandlers
from leistungsbot.handlers.fotos import FotoHandlers
from leistungsbot.handlers.general import GeneralHandlers
from leistungsbot.handlers.gruppen import GruppenHandlers
from leistungsbot.handlers.history import HistoryHandlers
from leistungsbot.handlers.inline import InlineHandlers
from leistungsbot.handlers.jahres import JahresHandlers
from leistungsbot.handlers.kassa import KassaHandlers
from leistungsbot.handlers.kontakt import KontaktHandlers
from leistungsbot.handlers.lifecycle import PollLifecycleHandlers
from leistungsbot.handlers.locations import LocationHandlers
from leistungsbot.handlers.polls import PollHandlers
from leistungsbot.handlers.statistik import StatistikHandlers
from leistungsbot.handlers.testmodus import TestmodusHandlers
from leistungsbot.handlers.verein import VereinHandlers
from leistungsbot.handlers.votes import VoteHandlers
from leistungsbot.handlers.zitate import ZitatHandlers
from leistungsbot.leistungs_db import LeistungsDB
from leistungsbot.states import LeistungsState
from leistungsbot.states import UserContext
from leistungsbot.testbot import TestBot

# States storage
# Now, you can pass storage to bot.
state_storage = StateMemoryStorage()  # you can init here another storage

# The hand written command list that used to sit here is gone - it had
# drifted far enough to advertise /mario, /show_participants, /reminde_me
# and /location_info, none of which have a handler. leistungsbot.Commands is
# the list now, and /help prints it.

logger = telebot.logger
telebot.logger.setLevel(logging.DEBUG)  # Outputs debug messages to console.

#: What people send when they were asked for a message
NOT_TEXT = (
    "photo",
    "document",
    "voice",
    "audio",
    "video",
    "video_note",
    "animation",
    "sticker",
    "location",
    "contact",
)


class LeistungsBot(
    GeneralHandlers,
    PollHandlers,
    PollLifecycleHandlers,
    LocationHandlers,
    HistoryHandlers,
    StatistikHandlers,
    VoteHandlers,
    AttendanceHandlers,
    BewertungHandlers,
    VereinHandlers,
    JahresHandlers,
    KontaktHandlers,
    KassaHandlers,
    ZitatHandlers,
    FotoHandlers,
    InlineHandlers,
    BeitrittHandlers,
    AppHandlers,
    GruppenHandlers,
    AdminHandlers,
    TestmodusHandlers,
    CallbackHandlers,
):
    """! The bot itself: the collaborators, and the handler wiring.

    The handlers live in `leistungsbot.handlers`, one module per workflow.
    They are mixed in rather than held as separate objects because they all
    reach for the same bot, helper and per user state.
    """

    #: Handler methods in registration order, see `register_handlers`.
    #: Kept as names rather than functions so the table can live on the
    #: class, right next to the methods it lists.
    MESSAGE_HANDLERS = (
        ("showIds", {"commands": Commands.SHOW_IDS.names}),
        ("stats", {"commands": Commands.STATS.names}),
        ("ViewTheLogsFile", {"commands": Commands.BOTLOGS.names}),
        ("help_command", {"commands": Commands.HELP.names}),
        ("purge", {"commands": Commands.PURGE.names}),
        ("alive", {"commands": Commands.ALIVE.names}),
        ("start", {"commands": Commands.START.names}),
        ("poll_now", {"commands": Commands.LEISTUNGSPOLL.names}),
        ("zusatz_poll", {"commands": Commands.ZUSATZPOLL.names}),
        ("konkurrenz_poll", {"commands": Commands.KONKURRENZPOLL.names}),
        ("jahres_poll", {"commands": Commands.JAHRESPOLL.names}),
        ("close_jahres_poll", {"commands": Commands.CLOSE_JAHRESPOLL.names}),
        ("send_reminder", {"commands": Commands.SENDREMINDER.names}),
        ("close_poll", {"commands": Commands.CLOSEPOLL.names}),
        ("sneaky_close_poll", {"commands": Commands.SNEAKY_CLOSEPOLL.names}),
        ("send_nudes", {"commands": Commands.SENDNUDES.names}),
        ("add_location", {"commands": Commands.ADD_LOCATION.names}),
        ("backup", {"commands": Commands.BACKUP.names}),
        (
            "remove_location_handler",
            {"commands": Commands.REMOVE_LOCATION.names},
        ),
        ("history", {"commands": Commands.HISTORY.names}),
        ("search_history", {"commands": Commands.SUCHE.names}),
        ("statistik", {"commands": Commands.STATISTIK.names}),
        ("slideshow", {"commands": Commands.SLIDESHOW.names}),
        ("leaderboard", {"commands": Commands.LEADERBOARD.names}),
        ("noshow", {"commands": Commands.NOSHOW.names}),
        ("zitat", {"commands": Commands.ZITAT.names}),
        ("zitate", {"commands": Commands.ZITATE.names}),
        ("album", {"commands": Commands.ALBUM.names}),
        ("forget_photo", {"commands": Commands.VERGISS.names}),
        ("bezahlt", {"commands": Commands.BEZAHLT.names}),
        ("kassa", {"commands": Commands.KASSA.names}),
        ("meinbeitrag", {"commands": Commands.MEINBEITRAG.names}),
        ("vorstand", {"commands": Commands.VORSTAND.names}),
        ("set_vorstand", {"commands": Commands.SET_VORSTAND.names}),
        ("members", {"commands": Commands.MITGLIEDER.names}),
        ("add_member", {"commands": Commands.MITGLIED.names}),
        ("applications", {"commands": Commands.ANTRAEGE.names}),
        ("admin_log", {"commands": Commands.ADMINLOG.names}),
        ("testmodus", {"commands": Commands.TESTMODUS.names}),
        ("rate_location_handler", {"commands": Commands.RATE_LOCATION.names}),
        ("app", {"commands": Commands.APP.names}),
        ("kontakt", {"commands": Commands.KONTAKT.names}),
        ("beitreten", {"commands": Commands.BEITRETEN.names}),
        ("show_locations", {"commands": Commands.SHOW_LOCATIONS.names}),
        ("message_command", {"commands": Commands.MESSAGE.names}),
        ("newcomers", {"content_types": ["new_chat_members"]}),
        # No state filter, on purpose. `state="*"` reads as "in any state",
        # but telebot's StateFilter answers it with
        # `text == "*" and user_state is not None` - so it matches every
        # state except not being in one, and /cancel typed on its own was
        # silently ignored (#13). A handler without the filter matches
        # regardless of state; it wins over the state handlers below because
        # they are registered after it.
        ("cancel", {"commands": Commands.CANCEL.names}),
        # /switcheroo and /version used to sit at the very bottom of this
        # list, below the state handlers, which meant a state handler
        # swallowed them while a conversation was open - /switcheroo typed
        # during /leistungspoll arrived as a location name. See #17.
        ("switcheroo", {"commands": Commands.SWITCHEROO.names}),
        ("version", {"commands": Commands.VERSION.names}),
        # Below every command and above every state handler, so a mistyped
        # command is answered rather than read as the answer the open
        # conversation was waiting for. See #17.
        ("unknown_command", {"func": "is_unknown_command"}),
        ("get_poll_location", {"state": LeistungsState.normalLocation}),
        (
            "get_konkurrenz_location",
            {"state": LeistungsState.konkurrenzLocation},
        ),
        ("get_zusatz_location", {"state": LeistungsState.zusatzLocation}),
        ("remove_location", {"state": LeistungsState.removeLocation}),
        ("search_location", {"state": LeistungsState.searchLocation}),
        ("contact_message", {"state": LeistungsState.contactMessage}),
        (
            "contact_without_text",
            {
                "state": LeistungsState.contactMessage,
                "content_types": NOT_TEXT,
            },
        ),
        (
            "application_message",
            {"state": LeistungsState.applicationMessage},
        ),
        (
            "contact_without_text",
            {
                "state": LeistungsState.applicationMessage,
                "content_types": NOT_TEXT,
            },
        ),
        (
            "switcheroo_leistungstag_number",
            {"state": LeistungsState.switcherooLeistungstagNumber},
        ),
        (
            "switcheroo_alternate_location",
            {"state": LeistungsState.switcherooAlternateLocation},
        ),
        # Last: a photo may also be an answer to what a conversation above
        # has asked for.
        ("photo", {"content_types": ["photo", "document"]}),
    )

    def __init__(self) -> None:
        bot = telebot.TeleBot(lc.config["bot_token"])
        self.set_up(bot, Helper(bot))
        self.scheduler = Scheduler(self.bot, self.helper)
        #: Who is testing at the moment, by private chat
        self.sandboxes: dict[int, Sandbox] = {}
        #: There is none before `start_watchdog`
        self.watchdog: health.Watchdog | None = None
        #: Until when somebody counts as seen, by user
        self.seen: dict[int, float] = {}
        self.route_updates()

    def set_up(self, bot: telebot.TeleBot, helper: Helper) -> None:
        """! What a `Sandbox` needs as well"""
        self.bot = bot
        self.bot.add_custom_filter(custom_filters.StateFilter(self.bot))
        self.helper = helper
        self.last_text_nudes = datetime.min
        self.user_context: dict[int, UserContext] = {}
        self.register_handlers()

    def new_sandbox(self, database: Path) -> Sandbox:
        return Sandbox(self.bot, database)

    def context_of(self, update) -> UserContext:
        """! The scratch space belonging to whoever sent `update`

        `update` is a Message or a CallbackQuery - both carry `from_user`,
        which is the whole reason this takes the update and not an id.

        Everything half finished lives in here, keyed by user, so two people
        can run the same workflow at the same time.
        """
        return self.user_context.setdefault(update.from_user.id, UserContext())

    def remember_scratch(self, update, rand_id):
        """! Notes that `update`'s sender has a scratch file open

        The file itself is written by `Helper.store_to_rand_file`, which
        does not know who it is for. This is the other half: it puts the id
        where `process_cancel` will look for it, so abandoning the workflow
        cleans up rather than leaking a pickle. See #97.

        @param rand_id The id, or `None` - callers pass a return value
                       straight through
        @returns `rand_id`, unchanged
        """
        if rand_id is not None:
            self.context_of(update).scratch_ids.add(rand_id)
        return rand_id

    def forget_scratch(self, update, rand_id) -> None:
        """! Stops tracking a scratch file that has served its purpose

        The finishing paths go through `Helper.load_from_rand_file`, which
        deletes the file itself - this only keeps the set from growing.
        """
        self.context_of(update).scratch_ids.discard(rand_id)

    def discard_scratch(self, user_id: int) -> None:
        """! Deletes every scratch file `user_id` still has open

        Called when a workflow ends without reaching the button that would
        have consumed the file.
        """
        context = self.user_context.get(user_id)
        if not context:
            return
        for rand_id in context.scratch_ids:
            self.helper.discard_rand_file(rand_id)
        context.scratch_ids.clear()

    def sweep_scratch_files(self) -> int:
        """! Throws away scratch files left behind by earlier runs

        `discard_scratch` covers the user who cancels. Nothing covers the
        one who just stops answering, and the in-memory tracking does not
        survive a restart either - so the temp directory gets a pass at
        startup. See `Helper.sweep_rand_files`.

        @returns How many files were deleted
        """
        deleted = self.helper.sweep_rand_files()
        if deleted:
            logging.info("swept %d stale scratch files", deleted)
        return deleted

    def register_handlers(self) -> None:
        """! Points telebot at the handler methods, in order

        The order is load bearing and always was - it just used to be
        implied by where a `def` happened to sit in a 900 line `__init__`.
        Telebot dispatches to the first handler that matches, so a state
        handler listed above a command handler swallows that command.
        Reordering this list changes behaviour.

        A `"func"` in the table names a predicate method rather than
        holding one, so `MESSAGE_HANDLERS` stays a table of strings that
        can be read without resolving anything.
        """
        bot = self.bot

        bot.register_callback_query_handler(
            self.cal,
            func=DetailedTelegramCalendar.func(),
        )
        bot.register_callback_query_handler(
            self.callback_query,
            func=self.helper.filter(),
        )
        # Last, and without a filter: telebot stops at the first handler
        # that matches, so this only ever sees callback data neither of the
        # two above recognised. See #82.
        bot.register_callback_query_handler(
            self.unhandled_callback,
            func=None,
        )

        bot.register_inline_handler(self.inline_query, func=lambda query: True)
        bot.register_chat_join_request_handler(self.join_request)
        bot.register_my_chat_member_handler(self.chat_changed)

        # No `register_poll_answer_handler`: that hands every vote to a pool
        # of threads, and a vote carries nothing that says which one came
        # first. Changing your mind is two votes in a row, so they have to be
        # written in the order telegram delivered them. `route_updates` takes
        # care of them instead.

        for handler, kwargs in self.MESSAGE_HANDLERS:
            function = getattr(self, handler)
            kwargs = dict(kwargs)
            if "func" in kwargs:
                kwargs["func"] = getattr(self, kwargs["func"])
            if "commands" in kwargs:
                function = self.ends_the_conversation(function)
            # `@bot.message_handler` defaults content_types to text,
            # `register_message_handler` hands the None straight through and
            # a handler without content types matches every kind of message.
            # Passing it explicitly keeps these handlers text only, unless
            # the table says otherwise.
            kwargs.setdefault("content_types", ["text"])
            bot.register_message_handler(function, **kwargs)

    def ends_the_conversation(self, handler):
        """! Wraps a command handler so it starts from a clean state

        A command is the start of something, and telebot keeps a state
        until somebody deletes it. So /leistungspoll followed by
        /show_locations left `normalLocation` set, and the next line of
        chat was read as the location the *first* command had asked for -
        the second command looked like it had not happened. See #17.

        Only the command handlers get this. The state handlers below them
        are the conversation, and the inline buttons are not messages, so
        neither is wrapped.

        Deliberately not `discard_scratch`: ending the conversation is not
        the same as saying no to it, and the preview behind a 🍻publish
        button outlives the state that produced it. /cancel is what throws
        those away.
        """

        @functools.wraps(handler)
        def start_fresh(message):
            self.bot.delete_state(message.from_user.id, message.chat.id)
            return handler(message)

        return start_fresh

    def sync_calendar(self, background: bool = True):
        """! Brings the calendar up to date with the whole database

        The subscription in `Helper` only ever hears about *later* writes,
        so without this a calendar that is configured today stays empty
        until the next leistungstag is published. Repeating it at every
        start is deliberate: it is idempotent, and it is also how a
        calendar that somebody edited by hand finds its way back.

        In a thread by default. It is one api call per leistungstag, and
        the chat should not have to wait for the history before the bot
        answers.

        @param background Hand it to a thread instead of doing it here
        @returns The thread it started, or `None` when there was nothing
                 to do
        """
        if not self.helper.calendar:
            return None
        if not background:
            self.helper.calendar.backfill()
            return None
        thread = threading.Thread(
            target=self.helper.calendar.backfill,
            name="calendar-backfill",
            daemon=True,
        )
        thread.start()
        return thread

    def watch_polling(self, watchdog: health.Watchdog) -> None:
        """! Counts every round of the polling as a beat

        Telebot keeps its loop to itself, but the loop goes through
        `get_updates`. It returns at least every 20 seconds, with an empty
        list when nothing happened, and raises when telegram is out of reach.
        Both are a beat: telebot goes on trying during an outage, and a
        restart would not end it.
        """
        get_updates = self.bot.get_updates

        @functools.wraps(get_updates)
        def watched(*args, **kwargs):
            try:
                return get_updates(*args, **kwargs)
            finally:
                watchdog.beat("polling")

        self.bot.get_updates = watched

    def on_hang(self, stuck: list[str]) -> None:
        """! Ends the process, so that docker starts a new one

        `restart: always` only helps against a bot that is gone, and docker
        does nothing about one it has found to be unhealthy.
        """
        logging.critical("no sign of life from %s", ", ".join(stuck))
        try:
            self.bot.send_message(
                lc.config["chat_id"],
                "Hi Devs!!\nI häng, nix mehr ghört von: "
                f"{', '.join(stuck)}. I start mi neich.",
            )
        except Exception:
            logging.exception("could not tell the devs about the hang")
        # not sys.exit: that waits for the threads, and one of them is stuck
        os._exit(1)

    def start_watchdog(self) -> None:
        watchdog = health.Watchdog(self.on_hang)
        self.watch_polling(watchdog)
        self.watchdog = watchdog
        self.scheduler.on_tick = lambda: watchdog.beat("scheduler")
        watchdog.start()

    def infinite_poll(self):
        self.bot.infinity_polling()

    def poll(self):
        self.bot.polling()


#: How many seconds the end of a test waits for what is going on in it
PATIENCE = 10


class Sandbox(LeistungsBot):
    """! The bot somebody in the testing mode talks to

    See `leistungsbot.handlers.testmodus`. Nothing in here is shared with the
    real one, apart from the connection to telegram.
    """

    def __init__(
        self,
        real: telebot.TeleBot,
        database: Path,
    ) -> None:
        """! @param database The copy. Its folder is named after the private
        chat and the test: `42_a1b2`
        """
        self.folder = database.parent
        chat_id, test = self.folder.name.split("_")
        bot = TestBot(real, int(chat_id), test)
        self.set_up(bot, Helper(bot, LeistungsDB(database)))
        #: A thread of its own: the real bot has two for everybody, and a
        #: test must not keep them busy. Only one, which keeps the order.
        self.worker = ThreadPoolExecutor(1, f"testmodus-{chat_id}")

    def hand_over(self, process, update, message=None) -> None:
        """! Has the handlers look at an update, without waiting for them

        @param process What to call with a list of these updates
        @param message What to answer to if that fails
        """
        try:
            self.worker.submit(self.run, process, update, message)
        except RuntimeError:
            logging.info("an update came too late for the testing mode")

    def run(self, process, update, message) -> None:
        try:
            process([update])
        except Exception as error:
            self.helper.report_error(message, error)

    def silence(self) -> None:
        """! Finishes what was begun, and says nothing more after that

        Not for as long as it takes: this is on one of the real bot's two
        threads, and google may never answer.
        """
        wait([self.worker.submit(lambda: None)], timeout=PATIENCE)
        self.bot.over = True

    def close(self) -> None:
        self.worker.shutdown(wait=False, cancel_futures=True)


def main():
    parser = argparse.ArgumentParser(
        description="LeistungsBot - some realy weird bot.",
    )
    parser.add_argument(
        "--google",
        "-g",
        dest="google",
        help="Google api key",
    )
    parser.add_argument(
        "--token",
        "-t",
        dest="bot_token",
        help="Telegram bot token generated by @BotFather",
    )
    parser.add_argument(
        "--hash",
        dest="api_hash",
        help="api hash from my.telegram.org",
    )
    parser.add_argument(
        "--id",
        dest="api_id",
        help="api id from my.telegram.org",
    )
    parser.add_argument(
        "--chat",
        dest="chat_id",
        help="chat id for your private group, to view logs and errors",
    )
    parser.add_argument(
        "--leistungchat",
        dest="leistungschat_id",
        help="chat id from the main group",
    )
    parser.add_argument(
        "--eistungsadmin",
        dest="leistungsadmin_id",
        help="chat id from the admin group",
    )
    parser.add_argument(
        "--db",
        dest="sqlite.path",
        help="path to the sqlite database file",
    )
    parser.add_argument("--config", "-c", help="Provide a custom config file")

    args = parser.parse_args()
    lc.set_args(args, dots=True)
    print("Starting LeistungsBot")
    owners.warn_about_names()
    lb = LeistungsBot()
    lb.publish_commands()
    lb.sweep_scratch_files()
    lb.resume_tests()
    lb.start_web()
    lb.sync_calendar()
    lb.start_watchdog()
    lb.infinite_poll()
