"""Persistently track the group chats this bot belongs to.

The registry lives next to the SQLite database (`sqlite.path` -> `/data` on
the production volume), survives restarts, and is fed from real Telegram
updates as they pass through the bot.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from leistungsbot import leistungs_config as lc

logger = logging.getLogger(__name__)

GROUP_TYPES = frozenset({"group", "supergroup"})


def data_dir() -> Path:
    """Return the directory holding persistent bot data (e.g. `/data`)."""
    return Path(lc.config["sqlite"]["path"]).expanduser().parent


class GroupRegistry:
    """A small atomic JSON store mapping group chat ids to titles."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else None
        self._lock = threading.Lock()

    def _file(self) -> Path:
        return (
            self.path
            if self.path is not None
            else data_dir() / "joined_groups.json"
        )

    def _read_unlocked(self) -> dict[str, str]:
        path = self._file()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            logger.warning(
                "Ignoring unreadable group registry %s: %s",
                path,
                error,
            )
            return {}
        if isinstance(raw, dict):
            return {str(key): str(value) for key, value in raw.items()}
        if isinstance(raw, list):
            return {str(key): str(key) for key in raw}
        return {}

    def _write_unlocked(self, groups: dict[str, str]) -> None:
        path = self._file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps(groups, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(tmp, path)

    def note_message(self, message) -> None:
        """Record a group chat seen in a message update."""
        chat = getattr(message, "chat", None)
        if chat is None or getattr(chat, "type", None) not in GROUP_TYPES:
            return
        chat_id = str(chat.id)
        title = getattr(chat, "title", None) or chat_id
        try:
            with self._lock:
                groups = self._read_unlocked()
                if groups.get(chat_id) == title:
                    return
                groups[chat_id] = title
                self._write_unlocked(groups)
        except Exception:
            logger.exception("Could not save group registry %s", self._file())

    def note_chat_member(self, update) -> None:
        """Record joins or removals of the bot itself from `my_chat_member`."""
        chat = getattr(update, "chat", None)
        if chat is None or getattr(chat, "type", None) not in GROUP_TYPES:
            return
        status = getattr(
            getattr(update, "new_chat_member", None),
            "status",
            None,
        )
        chat_id = str(chat.id)
        try:
            with self._lock:
                groups = self._read_unlocked()
                if status in ("member", "administrator"):
                    groups[chat_id] = getattr(chat, "title", None) or chat_id
                elif status in ("left", "kicked"):
                    groups.pop(chat_id, None)
                else:
                    return
                self._write_unlocked(groups)
        except Exception:
            logger.exception("Could not save group registry %s", self._file())

    def note_update(self, update) -> None:
        """Record any group activity carried by a `telebot.types.Update`."""
        try:
            message = getattr(update, "message", None) or getattr(
                update,
                "edited_message",
                None,
            )
            if message is not None:
                self.note_message(message)
            member = getattr(update, "my_chat_member", None)
            if member is not None:
                self.note_chat_member(member)
        except Exception:
            logger.exception("Could not record group registry update")

    def groups(self) -> dict[str, str]:
        """Return a snapshot of known group chat ids to titles."""
        with self._lock:
            return self._read_unlocked()
