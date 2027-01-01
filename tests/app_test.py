# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""How people get to the mini app, and how its server starts."""

from __future__ import annotations

import json
import urllib.request
from unittest.mock import MagicMock

import pytest

from leistungsbot import leistungs_config as lc
from leistungsbot.web import app as web
from tests import support

URL = "https://app.example.com"


@pytest.fixture
def online(app, monkeypatch):
    monkeypatch.setitem(lc.config, "webapp_url", URL)
    monkeypatch.setitem(lc.config, "web_host", "127.0.0.1")
    monkeypatch.setitem(lc.config, "web_port", 0)
    app.bot.set_chat_menu_button = MagicMock()
    app.bot.get_me.return_value.username = "LeistungsBot"
    return app


def button(app):
    markup = json.loads(support.last_markup(app).to_json())
    return markup["inline_keyboard"][0][0]


@pytest.mark.parametrize("text", ["/app", "/start app"])
def test_in_private_it_opens_right_there(online, text):
    support.send_command(online, text, chat_type="private")

    assert button(online)["web_app"] == {"url": URL}


def test_in_a_group_it_leads_to_the_private_chat(online):
    """Telegram turns such a button down in a group"""
    support.send_command(online, "/app")

    assert button(online)["url"] == "https://t.me/LeistungsBot?start=app"
    assert "web_app" not in button(online)


def test_without_an_address_there_is_none(app):
    support.send_command(app, "/app", chat_type="private")

    support.assert_said(app, "ka App")
    assert web.start(app) is None


def test_it_is_served_and_put_on_the_menu(online, monkeypatch):
    started = []
    real = web.start
    monkeypatch.setattr(
        "leistungsbot.handlers.app.web.start",
        lambda bot: started.append(real(bot)) or started[0],
    )

    online.start_web()

    server = started[0].server
    try:
        port = server.effective_port
        address = f"http://127.0.0.1:{port}/static/app.js"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(address, timeout=5) as answer:
            assert answer.status == 200
            assert "Server" not in answer.headers
    finally:
        server.close()
    menu = online.bot.set_chat_menu_button.call_args.kwargs["menu_button"]
    assert menu.web_app.url == URL


def test_a_port_that_is_taken_does_not_stop_the_bot(
    online,
    monkeypatch,
    caplog,
):
    monkeypatch.setattr(
        "leistungsbot.web.app.waitress.create_server",
        MagicMock(side_effect=OSError("Address already in use")),
    )

    online.start_web()

    assert "could not start the web pages" in caplog.text
    online.bot.set_chat_menu_button.assert_not_called()


@pytest.mark.parametrize(
    ("proxies", "seen"),
    [(0, "127.0.0.1"), (1, "9.9.9.9"), (2, "8.8.8.8")],
)
def test_who_a_visitor_is_behind_proxies(online, monkeypatch, proxies, seen):
    monkeypatch.setitem(lc.config, "web_proxies", proxies)
    app = web.create_app(online)
    app.add_url_rule("/ip", "ip", lambda: web.request.remote_addr)

    answer = app.test_client().get(
        "/ip",
        headers={"X-Forwarded-For": "7.7.7.7, 8.8.8.8, 9.9.9.9"},
    )

    assert answer.text == seen
