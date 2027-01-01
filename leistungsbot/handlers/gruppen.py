# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Which chats the bot stays in.

It answers whoever talks to it, so without this anybody could take it along
into any group. An owner decides in the console (`leistungsbot.web.console`),
or by adding it themselves.
"""

from __future__ import annotations

import logging
import time

from telebot.apihelper import ApiTelegramException

from leistungsbot import adminlog
from leistungsbot import leistungs_config as lc
from leistungsbot import owners

#: Where telegram's ids of supergroups and channels begin
SUPERGROUP = -1000000000000

#: How exact "last seen" is, in seconds. Not every button has to be a write.
SEEN = 300

OWN_CHATS = {
    "leistungschat_id": "Leistungschat",
    "leistungsadmin_id": "Admin-Gruppn",
    "chat_id": "Dev-Chat",
    "backupchat_id": "Backup-Chat",
}


def own_chats() -> dict[str, str]:
    """! The ones from the configuration, which are always fine

    @returns What they are for, by id or @name
    """
    return {
        str(lc.config[key]): name
        for key, name in OWN_CHATS.items()
        if lc.config.get(key)
    }


def is_configured_by_name(chat) -> bool:
    """! Telegram does not care about upper and lower case in there"""
    name = f"@{chat.username}".lower()
    return name in {known.lower() for known in own_chats()}


def is_in_there(member) -> bool:
    if member.status == "restricted":
        return bool(member.is_member)
    return member.status in ("creator", "administrator", "member")


class GruppenHandlers:
    def note_seen(self, user) -> None:
        """! For the owner console. Never raises, nothing depends on it."""
        try:
            now = time.monotonic()
            if user is None or self.seen.get(user.id, 0) > now:
                return
            self.seen[user.id] = now + SEEN
            self.helper.db.noteSeen(user.id)
        except Exception:
            logging.warning("could not note who was here", exc_info=True)

    def chat_changed(self, update) -> None:
        """! Somebody has added the bot to a chat, or thrown it out

        @param update A `ChatMemberUpdated`, about the bot itself
        """
        try:
            self.look_at_chat(update)
        except Exception as error:
            logging.exception("could not handle a chat")
            self.helper.tell_the_devs(error, f"Chat: {update.chat.id}")

    def look_at_chat(self, update) -> None:
        chat = update.chat
        # one that is configured by its name needs no decision
        if chat.type == "private" or is_configured_by_name(chat):
            return
        present = is_in_there(update.new_chat_member)
        title = chat.title or str(chat.id)
        self.helper.db.noteChat(chat.id, title, present)
        if not present or is_in_there(update.old_chat_member):
            return
        if owners.is_owner(update.from_user):
            self.helper.db.setChatAllowed(chat.id, True)
            return
        if self.may_stay(chat):
            return
        self.bot.leave_chat(chat.id)
        self.helper.db.noteChat(chat.id, title, False)
        self.helper.log_action(
            None,
            adminlog.GROUP,
            chat=title,
            left=True,
            added_by=update.from_user.full_name,
        )
        self.tell_the_owners(
            f"{update.from_user.full_name} hot mi in „{title}“ ({chat.id}) "
            "gsteckt. Do ghör i ned hi, drum bin i wieder gaunga.",
        )

    def may_stay(self, chat) -> bool:
        if str(chat.id) in own_chats():
            return True
        allowed = self.helper.db.getChatAllowed(chat.id)
        if allowed is not None:
            return allowed
        if lc.config.get("group_mode") == "blacklist":
            return True
        return self.was_upgraded(chat.id)

    def was_upgraded(self, chat_id: int) -> bool:
        """! Whether it is one of ours under a new id

        A group that becomes a supergroup gets one, and telegram only tells
        when asked about the old one.
        """
        known = [name for name in own_chats() if name.startswith("-")]
        known += [
            chat["chat_id"]
            for chat in self.helper.db.getChats()
            if chat["allowed"] or (chat["present"] and chat["allowed"] is None)
        ]
        for group in map(int, known):
            if group < SUPERGROUP:
                continue
            try:
                # nobody notices this one
                self.bot.send_chat_action(group, "typing")
            except ApiTelegramException as error:
                if self.helper.migrated_chat_id(error) == chat_id:
                    return True
        return False

    def tell_the_owners(self, text: str) -> None:
        """! In private, and the devs if that reaches nobody"""
        reached = False
        for owner in owners.ids():
            try:
                self.bot.send_message(owner, text)
                reached = True
            except Exception:
                # one who never wrote to the bot
                logging.info("could not tell %s", owner, exc_info=True)
        if not reached:
            self.bot.send_message(lc.config["chat_id"], text)
