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
import shutil
import threading
from pathlib import Path

import telebot

from leistungsbot import Commands
from leistungsbot.testbot import MARK


class TestmodusHandlers:
    #: pytest takes it for a test otherwise
    __test__ = False

    #: Held while the mode is switched on or off
    switching = threading.Lock()

    def testmodus(self, message):
        try:
            if message.chat.type != "private":
                self.bot.reply_to(
                    message,
                    "Des geht nur privat, schreib mir direkt.",
                )
                return
            with self.switching:
                # before the permission: who loses it must get out again
                if message.chat.id in self.sandboxes:
                    self.stop_testing(message)
                elif not self.refused(message):
                    self.start_testing(message)
        except Exception as error:
            self.helper.report_error(message, error)

    def sandbox_root(self) -> Path:
        """! Where the copies are, one folder for each person testing

        Next to the database, so that they are still there after an update
        of the container, see `end_interrupted_tests`.
        """
        return self.helper.db.path().parent / "testmodus"

    def start_testing(self, message) -> None:
        folder = self.sandbox_root() / str(message.chat.id)
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        try:
            copy = self.helper.db.snapshot(folder / "leistungs_db.sqlite")
            sandbox = self.new_sandbox(message.chat.id, copy)
            self.bot.send_message(
                message.chat.id,
                "🧪 Da Testmodus is au. Wos du jetzt do herin mochst, "
                "passiert nur auf ana Kopie vo da Datenbank. Wos i in a "
                "aundare Gruppn oda wem aundan schickat, kummt zu dir, und "
                "da Kalender bleibt, wia er is. Mit /testmodus is wieder "
                "ois echt, und wos du probiert host, is weg.",
                reply_markup=telebot.types.ReplyKeyboardRemove(),
            )
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        # last: until they have been told, it has to be off
        self.sandboxes[message.chat.id] = sandbox

    def stop_testing(self, message) -> None:
        sandbox = self.sandboxes[message.chat.id]
        # If this fails they have not been told, and are still testing.
        self.bot.send_message(
            message.chat.id,
            "Da Testmodus is aus. Ob jetzt is wieder ois echt!",
            reply_markup=telebot.types.ReplyKeyboardRemove(),
        )
        del self.sandboxes[message.chat.id]
        sandbox.close()
        shutil.rmtree(
            self.sandbox_root() / str(message.chat.id),
            ignore_errors=True,
        )

    def end_interrupted_tests(self) -> None:
        """! Tells whoever was testing when the bot went down

        They would go on, and everything would be real.
        """
        for folder in self.sandbox_root().glob("*"):
            try:
                self.bot.send_message(
                    int(folder.name),
                    "I bin neich gstart, da Testmodus is damit aus. "
                    "Ob jetzt is wieder ois echt!",
                    reply_markup=telebot.types.ReplyKeyboardRemove(),
                )
            except Exception:
                logging.exception("could not end the test of %s", folder)
            shutil.rmtree(folder, ignore_errors=True)

    # ──────────────────────────────── routing ───────────────────────────────

    def route_updates(self) -> None:
        """! Puts the sandboxes in front of the handlers

        Instead of in the handlers: this way none of them can forget to ask
        whether somebody is testing.
        """
        self.real_messages = self.bot.process_new_messages
        self.real_callbacks = self.bot.process_new_callback_query
        self.bot.process_new_messages = self.route_messages
        self.bot.process_new_callback_query = self.route_callbacks
        self.bot.process_new_poll_answer = self.route_poll_answers

    def route_messages(self, messages) -> None:
        for message in messages:
            sandbox = self.sandboxes.get(message.chat.id)
            command = telebot.util.extract_command(message.text or "")
            if sandbox and command not in Commands.TESTMODUS.names:
                sandbox.hand_over(
                    sandbox.bot.process_new_messages,
                    message,
                    message,
                )
            else:
                self.real_messages([message])

    def route_callbacks(self, calls) -> None:
        for call in calls:
            chat_id = call.message.chat.id if call.message else None
            sandbox = self.sandboxes.get(chat_id)
            data = call.data or ""
            if sandbox and data.startswith(MARK):
                call.data = data.removeprefix(MARK)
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
