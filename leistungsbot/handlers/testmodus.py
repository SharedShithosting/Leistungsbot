# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""/testmodus: trying things out without anybody else noticing.

Whoever switches it on gets a bot of their own, a `Sandbox`. It works on a
copy of the database, has no calendar and no scheduler, and can only send into
the private chat it was started in (`leistungsbot.testbot`). What arrives from
that chat goes there, everything else goes on as usual.
"""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
from pathlib import Path

import telebot

from leistungsbot import Commands
from leistungsbot.testbot import MARK

DATABASE = "leistungs_db.sqlite"


class TestmodusHandlers:
    #: pytest takes it for a test otherwise
    __test__ = False

    def testmodus(self, message):
        # whether it is clear what the next messages are, real or a test
        known = False
        try:
            if message.chat.type != "private":
                self.bot.reply_to(
                    message,
                    "Des geht nur privat, schreib mir direkt.",
                )
                return
            # before the permission: who loses it must get out again
            if message.chat.id in self.sandboxes:
                self.stop_testing(message)
            elif not self.refused(message):
                self.start_testing(message)
            known = True
        except Exception as error:
            self.helper.report_error(message, error)
        finally:
            self.release(
                message.chat.id,
                known or message.chat.id in self.sandboxes,
            )

    def sandbox_root(self) -> Path:
        """! Where the copies are, one folder for each person testing

        Next to the database, so that they are still there after an update
        of the container, see `resume_tests`.
        """
        return self.helper.db.path().parent / "testmodus"

    def start_testing(self, message) -> None:
        # the second half tells the buttons of one test from the next one's
        folder = (
            self.sandbox_root() / f"{message.chat.id}_{secrets.token_hex(2)}"
        )
        # there is none, unless something went wrong
        for old in self.sandbox_root().glob(f"{message.chat.id}_*"):
            shutil.rmtree(old, ignore_errors=True)
        folder.mkdir(parents=True)
        try:
            # renamed once it is complete, for `resume_tests`
            copy = self.helper.db.snapshot(folder / "new.sqlite")
            sandbox = self.new_sandbox(copy.rename(folder / DATABASE))
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        # Before they are told: that can fail although the message arrived,
        # and testing without knowing does less harm than the opposite.
        self.sandboxes[message.chat.id] = sandbox
        self.bot.send_message(
            message.chat.id,
            "🧪 Da Testmodus is au. Wos du jetzt do herin mochst, "
            "passiert nur auf ana Kopie vo da Datenbank. Wos i in a "
            "aundare Gruppn oda wem aundan schickat, kummt zu dir, und "
            "da Kalender bleibt, wia er is. Mit /testmodus is wieder "
            "ois echt, und wos du probiert host, is weg.",
            reply_markup=telebot.types.ReplyKeyboardRemove(),
        )

    def stop_testing(self, message) -> None:
        sandbox = self.sandboxes[message.chat.id]
        # nothing from the test may come after the message below
        sandbox.silence()
        try:
            self.bot.send_message(
                message.chat.id,
                "Da Testmodus is aus. Ob jetzt is wieder ois echt!",
                reply_markup=telebot.types.ReplyKeyboardRemove(),
            )
        except Exception:
            # they do not know, so they are still testing
            sandbox.bot.over = False
            raise
        del self.sandboxes[message.chat.id]
        sandbox.close()
        shutil.rmtree(sandbox.folder, ignore_errors=True)

    def resume_tests(self) -> None:
        """! Goes on with the tests that were running when the bot went down

        Ending them would not be safe: telegram still delivers what was
        written in the meantime, and it was not meant to be real. Has to
        happen before the first update.
        """
        for folder in self.sandbox_root().glob("*_*"):
            try:
                database = folder / DATABASE
                if not database.exists():
                    # went down before the mode was on
                    shutil.rmtree(folder, ignore_errors=True)
                    continue
                sandbox = self.new_sandbox(database)
                self.sandboxes[sandbox.bot.tester] = sandbox
                self.bot.send_message(
                    sandbox.bot.tester,
                    "🧪 I bin neich gstart. Du bist no im Testmodus, mit "
                    "/testmodus is wieder ois echt.",
                )
            except Exception:
                logging.exception("could not go on with the test %s", folder)

    # ──────────────────────────────── routing ───────────────────────────────

    def route_updates(self) -> None:
        """! Puts the sandboxes in front of the handlers

        Instead of in the handlers: this way none of them can forget to ask
        whether somebody is testing.
        """
        #: What arrived while a chat was switching, by chat. Two threads work
        #: on the updates, so the ones after a /testmodus would be faster.
        self.held: dict[int, list[tuple]] = {}
        #: Those of them that are switching it on
        self.starting: set[int] = set()
        #: Reentrant, `release` goes through the routes once more
        self.routing = threading.RLock()
        self.real_messages = self.bot.process_new_messages
        self.real_callbacks = self.bot.process_new_callback_query
        self.bot.process_new_messages = self.route_messages
        self.bot.process_new_callback_query = self.route_callbacks
        self.bot.process_new_poll_answer = self.route_poll_answers

    def hold(self, chat_id, route, update) -> bool:
        """! @returns Whether the chat is switching, and this has to wait"""
        if chat_id not in self.held:
            return False
        self.held[chat_id].append((route, update))
        return True

    def release(self, chat_id, known: bool) -> None:
        """! Goes on with what arrived while the chat was switching

        @param known `False` if the mode could not be switched on. What was
               meant as a test is not done at all then.
        """
        with self.routing:
            waiting = self.held.pop(chat_id, [])
            self.starting.discard(chat_id)
            if known:
                for route, update in waiting:
                    route([update])
                return
        if waiting:
            try:
                self.bot.send_message(
                    chat_id,
                    "Da Testmodus is ned augaunga. Wos du seither gschriebn "
                    "oda druckt host, hob i ignoriert.",
                )
            except Exception:
                logging.exception("could not say what was ignored")

    def route_messages(self, messages) -> None:
        for message in messages:
            self.note_seen(message.from_user)
            with self.routing:
                self.route_message(message)

    def route_message(self, message) -> None:
        chat_id = message.chat.id
        command = telebot.util.extract_command(message.text or "")
        switch = command in Commands.TESTMODUS.names
        if switch and chat_id in self.starting:
            # Sent again because no answer came. Switching it off for that
            # would make whatever follows real.
            return
        if self.hold(chat_id, self.route_messages, message):
            return
        sandbox = self.sandboxes.get(chat_id)
        if switch:
            if message.chat.type == "private":
                self.held[chat_id] = []
                if not sandbox:
                    self.starting.add(chat_id)
            self.real_messages([message])
        elif sandbox:
            sandbox.hand_over(
                sandbox.bot.process_new_messages,
                message,
                message,
            )
        else:
            self.real_messages([message])

    def route_callbacks(self, calls) -> None:
        for call in calls:
            self.note_seen(call.from_user)
            with self.routing:
                self.route_callback(call)

    def route_callback(self, call) -> None:
        chat_id = call.message.chat.id if call.message else None
        if self.hold(chat_id, self.route_callbacks, call):
            return
        sandbox = self.sandboxes.get(chat_id)
        data = call.data or ""
        if sandbox and data.startswith(sandbox.bot.mark):
            call.data = data.removeprefix(sandbox.bot.mark)
            sandbox.hand_over(
                sandbox.bot.process_new_callback_query,
                call,
                call.message,
            )
        elif data.startswith(MARK):
            self.bot._exec_task(
                self.refuse_button,
                call,
                "Der Knopf is aus an Testmodus, und der is vorbei.",
            )
        elif sandbox:
            self.bot._exec_task(
                self.refuse_button,
                call,
                "Der Knopf is echt, und du bist im Testmodus. "
                "Mit /testmodus kummst wieder aussa.",
            )
        else:
            self.real_callbacks([call])

    def route_poll_answers(self, answers) -> None:
        """! Like `poll_answers` it must not raise, and keeps the order"""
        for answer in answers:
            # a copy, somebody may be switching it on right now
            for sandbox in list(self.sandboxes.values()):
                if answer.poll_id in sandbox.bot.polls:
                    sandbox.hand_over(sandbox.poll_answers, answer)
                    break
            else:
                self.poll_answers([answer])

    def refuse_button(self, call, text: str) -> None:
        try:
            self.bot.answer_callback_query(call.id, text, show_alert=True)
        except Exception:
            logging.warning("could not refuse a button", exc_info=True)
