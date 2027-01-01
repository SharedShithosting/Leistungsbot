# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The telegram side of the testing mode, see `handlers.testmodus`.

Handlers talk to a `TestBot` as if it was the real one. Whatever is meant for
another chat ends up in the chat of whoever is testing, below a line that says
where it would have gone.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import telebot
from telebot.apihelper import ApiTelegramException
from telebot.storage import StateMemoryStorage

from leistungsbot import leistungs_config as lc

#: What the data of every button sent while testing starts with. Such a button
#: outlives the testing mode, and the real bot must never act on it: the keys
#: in it belong to a database that is gone. Four characters follow, which are
#: different for every test.
MARK = "test:"
#: Telegram takes 64 bytes, and those have to fit as well
MAX_CALLBACK_DATA = 64 - len(MARK) - 4

CHATS = {
    "leistungschat_id": "Leistungschat",
    "leistungsadmin_id": "Admin-Gruppn",
    "chat_id": "Devs",
    "backupchat_id": "Backup-Chat",
}


def chat_name(chat_id) -> str:
    for key, name in CHATS.items():
        if str(lc.config.get(key)) == str(chat_id):
            return name
    return f"Chat {chat_id}"


def mark_buttons(markup, mark: str):
    """! A copy of `markup` whose buttons only work in the testing mode

    @param markup Any keyboard. The calendar library builds json.
    """
    if isinstance(markup, telebot.types.InlineKeyboardMarkup):
        markup = markup.to_json()
    if not isinstance(markup, str):
        return markup
    data = json.loads(markup)
    for row in data.get("inline_keyboard", []):
        for button in row:
            if "callback_data" in button:
                button["callback_data"] = mark + button["callback_data"]
    return json.dumps(data)


class TestBot(telebot.TeleBot):
    """! Sends through the real bot, but only ever into one chat

    Everything the handlers use is spelled out below. Anything else would be
    a request with a token telegram does not know, so a method that somebody
    forgets to add here fails instead of reaching a real chat.
    """

    #: pytest takes it for a test otherwise
    __test__ = False

    def __init__(self, real: telebot.TeleBot, tester: int, test: str) -> None:
        """! @param tester The private chat of whoever is testing
        @param test What tells this test from others, four characters
        """
        super().__init__(
            "0:testmodus",
            # it is given one, see `Sandbox.worker`
            threaded=False,
            # the default is one object that all bots share
            state_storage=StateMemoryStorage(),
        )
        self._real = real
        #: Nothing gets out anymore, the test has ended
        self.over = False
        self.mark = MARK + test
        self.tester = tester
        #: (chat, message id) of what another chat would have got
        self.redirected: set[tuple[str, int]] = set()
        #: The ids of the polls sent while testing
        self.polls: set[str] = set()

    @property
    def real(self) -> telebot.TeleBot:
        if self.over:
            raise RuntimeError("this test has ended")
        return self._real

    def is_tester(self, chat_id) -> bool:
        return str(chat_id) == str(self.tester)

    def was_redirected(self, chat_id, message_id) -> bool:
        return (str(chat_id), message_id) in self.redirected

    def note(self, chat_id, text: str) -> None:
        """! Tells the tester what would happen in another chat"""
        self.real.send_message(
            self.tester,
            f"🧪 {chat_name(chat_id)}: {text}",
            disable_notification=True,
        )

    # ──────────────────────────────── sending ───────────────────────────────

    def deliver(self, method: str, chat_id, *args, **kwargs):
        if "reply_markup" in kwargs:
            kwargs["reply_markup"] = mark_buttons(
                kwargs["reply_markup"],
                self.mark,
            )
        elsewhere = not self.is_tester(chat_id)
        if elsewhere:
            text = "de nächste Nachricht gangat durt hi"
            reply_to = kwargs.get("reply_to_message_id")
            if reply_to and not self.was_redirected(chat_id, reply_to):
                # that id means some other message in the tester's chat
                del kwargs["reply_to_message_id"]
                text += ", ois Antwort auf ane, de scho durt is"
            self.note(chat_id, text)
        message = getattr(self.real, method)(self.tester, *args, **kwargs)
        if elsewhere:
            # an album is several
            for one in message if isinstance(message, list) else [message]:
                self.redirected.add((str(chat_id), one.message_id))
        if method == "send_poll":
            self.polls.add(message.poll.id)
        return message

    # Keyword only from where the real ones take a `reply_markup`, so that it
    # cannot get past `deliver` unnoticed.

    def send_message(self, chat_id, text, **kwargs):
        return self.deliver("send_message", chat_id, text, **kwargs)

    def send_venue(
        self,
        chat_id,
        latitude,
        longitude,
        title,
        address,
        **kwargs,
    ):
        return self.deliver(
            "send_venue",
            chat_id,
            latitude,
            longitude,
            title,
            address,
            **kwargs,
        )

    def send_poll(self, chat_id, question, options, **kwargs):
        return self.deliver("send_poll", chat_id, question, options, **kwargs)

    def send_animation(self, chat_id, animation, **kwargs):
        return self.deliver("send_animation", chat_id, animation, **kwargs)

    def send_document(self, chat_id, document, **kwargs):
        # a backup outlives the test, and must not pass for a real one
        if "visible_file_name" in kwargs:
            kwargs["visible_file_name"] = f"TEST-{kwargs['visible_file_name']}"
            kwargs["caption"] = "🧪 Nur a Test, ned zum Wiederherstöhn!"
        return self.deliver("send_document", chat_id, document, **kwargs)

    def send_photo(self, chat_id, photo, **kwargs):
        return self.deliver("send_photo", chat_id, photo, **kwargs)

    def send_media_group(self, chat_id, media, **kwargs):
        return self.deliver("send_media_group", chat_id, media, **kwargs)

    def forward_message(self, chat_id, from_chat_id, message_id, **kwargs):
        if not self.is_here(from_chat_id, message_id):
            self.note(chat_id, "kriagat a Nachricht weitergleit")
            return SimpleNamespace(message_id=0)
        return self.deliver(
            "forward_message",
            chat_id,
            self.tester,
            message_id,
            **kwargs,
        )

    # ──────────────────────── messages already there ────────────────────────

    def is_here(self, chat_id, message_id) -> bool:
        """! Whether a message is in the tester's chat, and may be changed"""
        return self.is_tester(chat_id) or self.was_redirected(
            chat_id,
            message_id,
        )

    def edit_message_text(self, text, chat_id, message_id, **kwargs):
        if not self.is_here(chat_id, message_id):
            self.note(chat_id, f"a Nachricht hoassat jetzt:\n{text}")
            return True
        kwargs["reply_markup"] = mark_buttons(
            kwargs.get("reply_markup"),
            self.mark,
        )
        return self.real.edit_message_text(
            text,
            self.tester,
            message_id,
            **kwargs,
        )

    def edit_message_reply_markup(
        self,
        chat_id,
        message_id,
        reply_markup=None,
    ):
        if not self.is_here(chat_id, message_id):
            self.note(chat_id, "a Nachricht kriagat aundare Knöpf")
            return True
        return self.real.edit_message_reply_markup(
            self.tester,
            message_id,
            reply_markup=mark_buttons(reply_markup, self.mark),
        )

    def delete_message(self, chat_id, message_id):
        if not self.is_tester(chat_id):
            self.note(chat_id, "a Nachricht wurad glöscht")
        if not self.is_here(chat_id, message_id):
            return True
        return self.real.delete_message(self.tester, message_id)

    def stop_poll(self, chat_id, message_id):
        if not self.is_tester(chat_id):
            self.note(chat_id, "da Poll wurad zuagmocht")
        if not self.is_here(chat_id, message_id):
            # what telegram says about a poll that is not there. Its votes
            # cannot be read without really closing it.
            raise ApiTelegramException(
                "stopPoll",
                None,
                {
                    "error_code": 400,
                    "description": "Bad Request: real poll, left alone",
                },
            )
        return self.real.stop_poll(self.tester, message_id)

    def pin_chat_message(self, chat_id, message_id):
        self.note(chat_id, "de Nachricht wurad augheft")
        return True

    def unpin_chat_message(self, chat_id, message_id):
        self.note(chat_id, "de Nachricht wurad obgnumma")
        return True

    # ───────────────────────────── members, menus ───────────────────────────

    def create_chat_invite_link(self, chat_id, **kwargs):
        self.note(chat_id, "es gabat an neichn Einladungslink")
        return SimpleNamespace(invite_link="(Link ausm Testmodus)")

    def approve_chat_join_request(self, chat_id, user_id):
        self.note(chat_id, f"{user_id} kamat eine")
        return True

    def unban_chat_member(self, chat_id, user_id, **kwargs):
        self.note(chat_id, f"{user_id} warat nimma gsperrt")
        return True

    def leave_chat(self, chat_id):
        self.note(chat_id, "i warat gaunga")
        return True

    def send_chat_action(self, chat_id, action, **kwargs):
        return True

    def set_my_commands(self, commands, **kwargs):
        return True

    def delete_my_commands(self, **kwargs):
        return True

    def set_chat_menu_button(self, **kwargs):
        return True

    # ─────────────────────────── only asks telegram ─────────────────────────

    def get_me(self):
        return self.real.get_me()

    def get_chat(self, chat_id):
        return self.real.get_chat(chat_id)

    def get_chat_member(self, chat_id, user_id):
        return self.real.get_chat_member(chat_id, user_id)

    def get_chat_administrators(self, chat_id):
        return self.real.get_chat_administrators(chat_id)

    def get_file(self, file_id):
        return self.real.get_file(file_id)

    def download_file(self, file_path):
        return self.real.download_file(file_path)

    def answer_inline_query(self, inline_query_id, results, **kwargs):
        return self.real.answer_inline_query(
            inline_query_id,
            results,
            **kwargs,
        )

    def answer_callback_query(self, callback_query_id, text=None, **kwargs):
        return self.real.answer_callback_query(
            callback_query_id,
            text,
            **kwargs,
        )
