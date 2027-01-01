# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Who a request is from, according to telegram's signature."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from datetime import timedelta
from urllib.parse import urlencode

import pytest
from telebot.util import validate_web_app_data

from leistungsbot.web import auth

TOKEN = "123456:TEST-TOKEN"
NOW = datetime(2027, 1, 1, 12, 0)


def init_data(token=TOKEN, when=NOW, user=None, **extra) -> str:
    """What telegram hands to the page"""
    if user is None:
        user = {"id": 42, "first_name": "Alma", "last_name": "Ä"}
    fields = {
        "auth_date": str(int(when.timestamp())),
        "query_id": "AAE",
        "signature": "abc",
        "user": json.dumps(user, ensure_ascii=False),
        **extra,
    }
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def check(data, now=NOW):
    return auth.mini_app_user(data, TOKEN, now)


def test_somebody_from_telegram_is_known():
    assert check(init_data()) == auth.User(42, "Alma Ä")


def test_the_helper_signs_like_telegram():
    """Against somebody else's implementation of the check"""
    assert validate_web_app_data(TOKEN, init_data())


@pytest.mark.parametrize(
    "forged",
    [
        "",
        "user=%7B%22id%22%3A42%7D",
        "hash=",
        "hash=%FF%C3%A4",
        init_data(token="654321:OTHER"),
        init_data().replace("42", "43"),
        init_data() + "&user=%7B%22id%22%3A43%7D",
        init_data()[:-1],
    ],
)
def test_anybody_else_is_not(forged):
    assert check(forged) is None


@pytest.mark.parametrize(
    "user",
    [[], "Alma", {"first_name": "Alma"}, {"id": "42"}, {"id": True}],
)
def test_signed_nonsense_is_nobody(user):
    assert check(init_data(user=user)) is None


def test_without_a_user_it_is_nobody():
    assert check(init_data(user="null")) is None


def test_it_does_not_last_forever():
    almost = NOW + auth.MINI_APP_LASTS - timedelta(minutes=1)
    assert check(init_data(), almost)
    assert check(init_data(), almost + timedelta(minutes=2)) is None


def test_it_is_not_from_the_future():
    assert check(init_data(when=NOW + timedelta(seconds=30)))
    assert check(init_data(when=NOW + timedelta(hours=1))) is None
    assert check(init_data(auth_date="soon")) is None
    assert check(init_data(auth_date="9" * 400)) is None
