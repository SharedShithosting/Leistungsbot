# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Who somebody is, going by what telegram has signed.

Nothing else a browser sends is to be believed. The signature is made with
the bot token, which only telegram and the bot know.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from urllib.parse import parse_qsl

#: The page gets its proof once, when it is opened
MINI_APP_LASTS = timedelta(hours=12)
#: The login of the owner console is used right away, and only once
LOGIN_LASTS = timedelta(minutes=5)
#: How far telegram's clock may be ahead of this one
CLOCK_SKEW = timedelta(minutes=1)


@dataclass(frozen=True)
class User:
    """! Like the one of telebot, as far as `leistungsbot.actions` cares"""

    id: int
    full_name: str


def mini_app_user(init_data: str, token: str, now: datetime) -> User | None:
    """! Who opened the mini app

    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app

    @param init_data `Telegram.WebApp.initData`, as it is
    @returns `None` unless it is genuine and recent
    """
    fields = parse_qsl(init_data, keep_blank_values=True)
    signed = dict(fields)
    if len(signed) != len(fields):
        return None
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    if not is_genuine(signed, key) or not is_recent(
        signed,
        now,
        MINI_APP_LASTS,
    ):
        return None
    try:
        user = json.loads(signed.get("user", "null"))
    except ValueError:
        return None
    return user_from(user)


def widget_user(signed, token: str, now: datetime) -> User | None:
    """! Who logged in with the Telegram Login Widget

    https://core.telegram.org/widgets/login#checking-authorization

    The key is another one than for the mini app, so neither proof can be
    used for the other.

    @param signed What the widget has sent, as strings
    @returns `None` unless it is genuine and recent
    """
    if not isinstance(signed, dict) or not all(
        isinstance(text, str) for text in signed.values()
    ):
        return None
    key = hashlib.sha256(token.encode()).digest()
    if not is_genuine(signed, key) or not is_recent(signed, now, LOGIN_LASTS):
        return None
    try:
        return user_from({**signed, "id": int(signed.get("id", ""))})
    except ValueError:
        return None


def is_genuine(signed: dict[str, str], key: bytes) -> bool:
    """! @param signed Everything telegram sent, with the `hash`"""
    text = "\n".join(
        f"{name}={signed[name]}" for name in sorted(signed) if name != "hash"
    )
    try:
        content, claimed = text.encode(), signed.get("hash", "").encode()
    except UnicodeEncodeError:
        # half a character, which telegram does not send
        return False
    expected = hmac.new(key, content, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), claimed)


def is_recent(signed: dict[str, str], now: datetime, lasts: timedelta) -> bool:
    try:
        sent = int(signed.get("auth_date", ""))
        age = timedelta(seconds=now.timestamp() - sent)
    except (ValueError, OverflowError):
        return False
    return -CLOCK_SKEW <= age <= lasts


def user_from(user) -> User | None:
    if not isinstance(user, dict) or type(user.get("id")) is not int:
        return None
    names = (user.get("first_name"), user.get("last_name"))
    return User(user["id"], " ".join(str(name) for name in names if name))
