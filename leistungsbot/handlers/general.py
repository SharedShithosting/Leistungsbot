# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The commands that are not about a leistungstag at all."""

from __future__ import annotations

import logging

import telebot
from telebot.apihelper import ApiTelegramException

from leistungsbot import Commands
from leistungsbot import _version
from leistungsbot import leistungs_config as lc
from leistungsbot import owners
from leistungsbot.states import LeistungsState

#: Every name telebot will match as a command, aliases included.
KNOWN_COMMANDS = frozenset(
    name for command in Commands.ALL for name in command.names
)


class GeneralHandlers:
    """The commands that are not about a leistungstag at all."""

    def is_unknown_command(self, message) -> bool:
        """! Whether `message` is a command nothing above this handles

        Telebot has no such filter: a command handler matches its own
        names and that is all, so anything starting with a slash that is
        not in the registry fell through to whichever state handler was
        listening and was read as an answer. A typo in the middle of
        /add_location became a location name. See #17.
        """
        text = (message.text or "").strip()
        if not text.startswith("/"):
            return False
        word = text.split(maxsplit=1)[0]
        # telegram lets a command be addressed at a bot: /help@leistungsbot
        return word[1:].split("@", 1)[0] not in KNOWN_COMMANDS

    def unknown_command(self, message):
        """! Answers a command that does not exist

        Does not end the conversation. A mistyped command is the one case
        where the sender clearly did not mean to start something new, and
        dropping their half finished workflow over a typo would be worse
        than the typo.
        """
        self.bot.reply_to(
            message,
            "So an Befehl hob i ned. Schau amoi in /help eine.",
        )

    def help_command(self, message):
        try:
            self.bot.reply_to(
                message,
                "Eiso i hüf da do ned...na guat, do host:\n\n"
                + Commands.help_text(self.access_of(message)),
            )
        except Exception as error:
            self.helper.report_error(message, error)
        self.refresh_private_menu(message)

    def alive(self, message):
        self.bot.reply_to(
            message,
            f"Hey {message.from_user.username}, Ready To Serve You in version {_version.__version__}",
        )

    def start(self, message):
        try:
            if (
                self.rate_from_link(message)
                or self.contact_from_link(message)
                or self.application_from_link(message)
                or self.app_from_link(message)
            ):
                return
        except Exception as error:
            self.helper.report_error(message, error)
            return
        self.bot.reply_to(
            message,
            f"Heya {message.from_user.username}, I am there to help you in polls. But this cmd is bit old try /help.",
        )
        self.refresh_private_menu(message)

    def version(self, message):
        self.bot.reply_to(
            message,
            f"LeistungsBot - {_version.__version__}",
        )

    def cancel(self, message):
        try:
            self.process_cancel(message)
        except Exception as error:
            self.helper.report_error(message, error)

    def send_nudes(self, message):
        try:
            if message.chat.type != "private":
                self.bot.reply_to(
                    message,
                    "Bist deppad? Des is nix fürn Gruppen chat, du Drecksau.",
                )
            else:
                self.process_send_nudes(message.chat.id)
        except Exception as error:
            self.helper.report_error(message, error)

    def message_command(self, message: telebot.types.Message):
        try:
            self.bot.set_state(
                message.from_user.id,
                LeistungsState.remindePoll,
                message.chat.id,
            )

            if not self.helper.sender_has_permission(message):
                self.bot.reply_to(
                    message,
                    "Diese Funktion ist nicht für den Pöbel gedacht.",
                )
                return

            # print(f'Message: {message.text}')
            command_parts = message.text.strip().split()
            if len(command_parts) < 2:
                self.bot.reply_to(
                    message,
                    "Jo, do muast jetzt scho dazuaschreiben wost willst. Probiers numoi",
                )
                return

            self.bot.set_state(
                message.from_user.id,
                LeistungsState.genericLeistungsmessage,
                message.chat.id,
            )

            self.bot.reply_to(
                message,
                "Wüst des auf irgend an poll replyen?",
                reply_markup=self.helper.open_polls_button(True),
            )

        except Exception as error:
            self.helper.report_error(message, error)

    def access_of(self, message) -> Commands.Access:
        """! How much of the command list `message`'s sender may see

        Mirrors the two checks the handlers themselves use. It only decides
        what `/help` prints - a sender who talks their way past this still
        meets the handler's own check.
        """
        try:
            return self.resolve_access(message)
        except Exception:
            # not reachable from this chat, or telegram said no - the
            # public list is the safe answer, not an error
            logging.debug("could not resolve admin status", exc_info=True)
        return Commands.Access.PUBLIC

    def resolve_access(self, message) -> Commands.Access:
        """! Like `access_of`, but raises when telegram cannot be asked"""
        if owners.is_owner(message.from_user):
            return Commands.Access.OWNER
        if self.helper.sender_has_permission(message):
            return Commands.Access.ADMIN
        return Commands.Access.PUBLIC

    def publish_commands(self) -> None:
        """! Hands the command lists to telegram, for the in-app menu

        Everybody gets the public commands. The admin ones go only where an
        admin reads them: to the administrators of the leistungschat, to the
        admin group, and to each administrator's private chat with the bot.
        Telegram shows the most specific list that applies.

        Called from `main`, not from `__init__` - this is an api call, and a
        freshly constructed bot must stay usable without one.
        """
        scopes = telebot.types
        self.publish_menu(Commands.Access.PUBLIC)

        leistungschat_id = lc.config["leistungschat_id"]
        self.publish_menu(
            Commands.Access.ADMIN,
            scopes.BotCommandScopeChatAdministrators(leistungschat_id),
        )

        # A list for a whole chat is seen by every member. Somebody running
        # both groups as one must not get the admin commands shown to all.
        admin_group_id = lc.config["leistungsadmin_id"]
        if str(admin_group_id) != str(leistungschat_id):
            self.publish_menu(
                Commands.Access.ADMIN,
                scopes.BotCommandScopeChat(admin_group_id),
            )

        try:
            admins = self.bot.get_chat_administrators(leistungschat_id)
        except Exception:
            logging.warning("could not list the admins", exc_info=True)
            return
        decided = self.helper.db.getAccessList()
        for user_id in decided:
            self.update_menu(user_id)
        for admin in admins:
            if admin.user.is_bot or admin.user.id in decided:
                continue
            owner = owners.is_owner(admin.user)
            # Fails for an admin who never wrote to the bot, there is no
            # chat yet. `refresh_private_menu` catches up once they do.
            self.publish_menu(
                Commands.Access.OWNER if owner else Commands.Access.ADMIN,
                scopes.BotCommandScopeChat(admin.user.id),
            )

    def publish_menu(
        self,
        access: Commands.Access,
        scope: telebot.types.BotCommandScope | None = None,
    ) -> None:
        """! Publishes what `access` may see to `scope`, or to everybody

        Never raises: a bot that cannot publish its menu is still a working
        bot, and one scope failing says nothing about the next.
        """
        try:
            self.bot.set_my_commands(
                Commands.as_telebot(Commands.visible_to(access)),
                scope=scope,
            )
        except Exception:
            logging.warning(
                "could not publish the %s commands to %s",
                access.value,
                scope.to_json() if scope else "everybody",
                exc_info=True,
            )

    def update_menu(self, user_id: int) -> None:
        """! Brings somebody's private menu in line, without them around"""
        try:
            self.show_menu(self.access_by_id(user_id), user_id)
        except Exception:
            # not knowing is no reason to take the menu away
            logging.warning("could not refresh the menu", exc_info=True)

    def access_by_id(self, user_id: int) -> Commands.Access:
        if user_id in owners.ids():
            return Commands.Access.OWNER
        try:
            if self.helper.user_has_permission(user_id):
                return Commands.Access.ADMIN
        except ApiTelegramException as error:
            # what telegram says about somebody it never saw in there
            if error.error_code != 400:
                raise
        return Commands.Access.PUBLIC

    def show_menu(self, access: Commands.Access, chat_id: int) -> None:
        scope = telebot.types.BotCommandScopeChat(chat_id)
        if access is Commands.Access.PUBLIC:
            # back to the list everybody gets
            self.bot.delete_my_commands(scope=scope)
        else:
            self.publish_menu(access, scope)

    def refresh_private_menu(self, message) -> None:
        """! Brings the sender's private menu in line with their access

        `publish_commands` runs once at startup. This covers whoever opens a
        chat with the bot, or is promoted or demoted, after that.
        """
        if message.chat.type != "private":
            return
        try:
            self.show_menu(self.resolve_access(message), message.chat.id)
        except Exception:
            # not knowing is no reason to take the menu away
            logging.warning("could not refresh the menu", exc_info=True)

    def process_cancel(self, message, user_id: int | None = None) -> None:
        """! Ends whatever the sender was in the middle of

        @param message Where to answer, and whose author to clear by default
        @param user_id Who to clear instead, when that is not the author

        `user_id` has to be passed from a callback. The message an inline
        button sits on was sent by the bot, so its `from_user` is the bot's
        own account and clearing that state clears nothing - the button
        answered "Halt Stop." while leaving the presser exactly where they
        were. See #78.

        Also throws away whatever the workflow had pickled. A scratch file
        was only ever deleted by the button that consumed it, so cancelling
        a search or rejecting a preview used to leave one behind for good
        (#97).
        """
        self.bot.send_message(
            message.chat.id,
            "Halt Stop.",
            reply_markup=telebot.types.ReplyKeyboardRemove(),
        )
        if user_id is None:
            user_id = message.from_user.id
        self.bot.delete_state(user_id, message.chat.id)
        self.discard_scratch(user_id)

    def process_send_nudes(self, chat_id):
        self.helper.send_nude(chat_id)
