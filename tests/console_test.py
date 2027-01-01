# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The owner console, over http and on a real database."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import sqlite3
from datetime import datetime
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import schedule
from telebot.apihelper import ApiTelegramException

from leistungsbot import health
from leistungsbot import leistungs_config as lc
from leistungsbot.verein import Role
from leistungsbot.web.app import create_app
from leistungsbot.web.console import ATTEMPTS
from leistungsbot.web.console import COOKIE
from leistungsbot.web.console import SESSION
from leistungsbot.web.console import WINDOW
from tests import support
from tests.web_auth_test import init_data

OWNER = 42
SAFE = {"GET", "HEAD", "OPTIONS"}


def login_data(user_id=OWNER, when=None, token="123456:TEST-TOKEN", **extra):
    """What telegram's login widget hands over"""
    fields = {
        "id": str(user_id),
        "first_name": "Alma",
        "auth_date": str(int((when or datetime.now()).timestamp())),
        **extra,
    }
    text = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    key = hashlib.sha256(token.encode()).digest()
    signed = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    return {**fields, "hash": signed}


class Desk:
    """The browser of an owner"""

    def __init__(self, live):
        self.app = create_app(live)
        self.now = 1000.0
        self.app.extensions["console"].clock = lambda: self.now
        self.client = self.app.test_client()
        self.csrf = ""

    def ask(self, method, path, json=None, **kwargs):
        return self.client.open(
            path,
            method=method,
            json=json,
            base_url="https://localhost",
            headers={"X-CSRF-Token": self.csrf} if self.csrf else {},
            **kwargs,
        )

    def login(self, status=200, **who):
        answer = self.ask("POST", "/api/owner/login", login_data(**who))
        assert answer.status_code == status, answer.json
        if status == 200:
            self.csrf = self.get("/me")["csrf"]
        return answer

    def get(self, path, status=200):
        answer = self.ask("GET", f"/api/owner{path}")
        assert answer.status_code == status, answer.json
        return answer.json

    def post(self, path, status=200, **json):
        answer = self.ask("POST", f"/api/owner{path}", json)
        assert answer.status_code == status, answer.json
        return answer.json


@pytest.fixture
def owned(live, monkeypatch):
    monkeypatch.setitem(lc.config, "owner_ids", (OWNER,))
    live.scheduler.schedule = schedule.Scheduler()
    live.bot.get_me.return_value.username = "LeistungsBot"
    return live


@pytest.fixture
def desk(owned):
    return Desk(owned)


@pytest.fixture
def inside(desk):
    desk.login()
    return desk


def routes(desk):
    for rule in desk.app.url_map.iter_rules():
        if rule.rule.startswith("/api/owner"):
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                yield method, rule.rule.replace("<int:user_id>", "43")


OPEN = {("GET", "/api/owner/widget"), ("POST", "/api/owner/login")}


# --- who gets in --------------------------------------------------------


def test_an_owner_logs_in(desk, owned):
    answer = desk.login()

    cookie = answer.headers["Set-Cookie"]
    for part in (COOKIE, "Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert part in cookie
    assert desk.get("/me")["name"] == "Alma"
    assert owned.db.getAdminLog(1)[0]["action"] == "konsole"


def test_nobody_else_does(desk):
    answer = desk.login(status=403, user_id=43)

    assert "Set-Cookie" not in answer.headers
    desk.get("/people", status=401)


@pytest.mark.parametrize(
    "signed",
    [
        {**login_data(), "id": "43"},
        login_data(token="1:OTHER"),
        login_data(when=datetime.now() - timedelta(minutes=6)),
        login_data(when=datetime.now() + timedelta(minutes=5)),
        login_data(user_id="eckphi"),
        {**login_data(), "id": 42},
        # what json allows and utf-8 does not
        {**login_data(), "first_name": "\ud800"},
        {k: v for k, v in login_data().items() if k != "hash"},
        {},
        [],
        None,
    ],
)
def test_a_login_that_is_none(desk, signed):
    answer = desk.ask("POST", "/api/owner/login", signed)

    assert answer.status_code == 401
    assert "Set-Cookie" not in answer.headers


def test_the_proof_of_the_mini_app_is_not_one(desk):
    """Every admin has one of these, for another purpose"""
    from urllib.parse import parse_qsl

    signed = dict(parse_qsl(init_data(when=datetime.now(), id="42")))

    assert desk.ask("POST", "/api/owner/login", signed).status_code == 401
    answer = desk.client.get(
        "/api/me",
        headers={"Authorization": f"tma {login_data()}"},
    )
    assert answer.status_code == 401


def test_a_login_is_good_for_one_time(desk):
    signed = login_data()

    assert desk.ask("POST", "/api/owner/login", signed).status_code == 200
    assert desk.ask("POST", "/api/owner/login", signed).status_code == 401


def test_nothing_without_a_login(desk):
    answers = {
        route: desk.ask(*route).status_code
        for route in routes(desk)
        if route not in OPEN
    }

    assert len(answers) > 6
    assert set(answers.values()) == {401}


def test_no_change_without_the_token_of_the_session(inside, owned):
    """Another website can make the browser send a request, not this"""
    inside.csrf = "wrong"
    answers = {
        route: inside.ask(*route).status_code
        for route in routes(inside)
        if route not in OPEN and route[0] not in SAFE
    }

    assert len(answers) >= 4
    assert set(answers.values()) == {403}
    assert owned.db.getAccessList() == {}


def test_somebody_who_is_no_owner_anymore(inside, monkeypatch):
    monkeypatch.setitem(lc.config, "owner_ids", (43,))

    inside.get("/people", status=403)


def test_a_session_ends(inside):
    inside.now += SESSION - 1
    inside.get("/me")
    inside.now += 2
    inside.get("/me", status=401)


def test_logging_out(inside):
    token = inside.client.get_cookie(COOKIE, "localhost").value
    inside.post("/logout")
    inside.client.set_cookie(COOKIE, token, secure=True)

    inside.get("/me", status=401)


def test_trying_again_and_again(desk):
    for _ in range(ATTEMPTS):
        assert desk.ask("POST", "/api/owner/login", {}).status_code == 401
    desk.login(status=429)

    desk.now += WINDOW + 1
    desk.login()


@pytest.mark.parametrize(
    ("address", "status"),
    [
        ("192.168.1.7", 200),
        ("::ffff:192.168.1.7", 200),
        ("8.8.8.8", 403),
        ("", 403),
    ],
)
def test_only_from_some_networks(desk, monkeypatch, address, status):
    networks = (ipaddress.ip_network("192.168.0.0/16"),)
    monkeypatch.setitem(lc.config, "console_networks", networks)

    for path in ("/owner", "/api/owner/widget"):
        answer = desk.ask(
            "GET",
            path,
            environ_base={"REMOTE_ADDR": address},
        )
        assert answer.status_code == status


def test_there_is_none_without_owner_ids(live):
    """A name from `usernames` is not enough for this"""
    client = create_app(live).test_client()

    assert client.get("/owner").status_code == 404
    assert client.get("/api/owner/me").status_code == 404


def test_the_page_lets_telegrams_button_in_and_nobody_frame_it(desk):
    for path in ("/owner", "/owner/login?id=42"):
        answer = desk.ask("GET", path)
        rules = answer.headers["Content-Security-Policy"]
        assert answer.status_code == 200
        assert "frame-src https://oauth.telegram.org" in rules
        assert "frame-ancestors 'none'" in rules
    for _ in range(3):
        assert desk.get("/widget") == {"bot": "LeistungsBot"}
    # everybody can ask for it, and that must not be one for telegram each
    assert desk.app.extensions["leistungsbot"].bot.get_me.call_count <= 1


# --- people -------------------------------------------------------------


def test_everybody_the_bot_knows(inside, owned):
    berta = owned.db.rememberMember(43, "Berta")
    owned.db.toggleRole(Role.KASSIER, berta)
    owned.db.setAccess(45, False)
    owned.bot.get_chat_administrators.return_value = [
        SimpleNamespace(
            user=SimpleNamespace(id=44, full_name="Carla", is_bot=False),
        ),
    ]

    shown = {one["user_id"]: one for one in inside.get("/people")}

    assert shown[43]["name"] == "Berta"
    assert shown[43]["last_seen"]
    assert shown[43]["roles"] == ["Kassier/in"]
    assert (shown[43]["chat_admin"], shown[43]["decided"]) == (False, None)
    assert shown[44]["chat_admin"] is True
    assert shown[45]["decided"] is False
    assert shown[OWNER]["owner"] is True


def test_telegram_not_answering_is_said_so(inside, owned):
    owned.bot.get_chat_administrators.side_effect = RuntimeError("down")

    assert inside.get("/people")[0]["chat_admin"] is None


def test_granting_and_revoking(inside, owned):
    owned.plebs.add(43)
    owned.db.rememberMember(43, "Berta")
    permissions = inside.app.extensions["permissions"]
    assert not permissions.is_admin(43)

    assert "Berta" in inside.post("/people/43/access", admin="grant")["done"]
    # at once, and not when what was remembered runs out
    assert permissions.is_admin(43)
    inside.post("/people/43/access", admin="revoke")
    assert not permissions.is_admin(43)
    inside.post("/people/43/access", admin="telegram")
    assert owned.db.getAccessList() == {}

    entry = owned.db.getAdminLog(3)[-1]
    assert entry["action"] == "zugriff"
    assert entry["details"] == {"member": "Berta", "admin": "grant"}


def test_a_decision_that_is_none(inside, owned):
    inside.post("/people/43/access", status=400, admin="maybe")
    inside.post("/people/43/access", status=400)
    inside.post(f"/people/{2**60}/access", status=400, admin="grant")

    assert owned.db.getAccessList() == {}


# --- groups -------------------------------------------------------------


def test_the_groups(inside, owned):
    owned.db.noteChat(-5001, "Kegelrunde", True)
    owned.db.noteChat(support.LEISTUNGSCHAT_ID, "Die Runde", True)

    shown = inside.get("/groups")

    assert shown["mode"] == "whitelist"
    by_id = {one["chat_id"]: one for one in shown["groups"]}
    assert by_id["-1002"]["title"] == "Die Runde"
    assert by_id["-1002"]["purpose"] == "Leistungschat"
    assert by_id["-5001"]["allowed"] is None
    assert by_id["-5001"]["present"] is True


def test_blocking_a_group_leaves_it(inside, owned):
    owned.db.noteChat(-5001, "Kegelrunde", True)
    owned.bot.get_chat.return_value = SimpleNamespace(title="Kegelrunde")

    inside.post("/groups", chat_id=-5001, allowed=False)

    owned.bot.leave_chat.assert_called_once_with(-5001)
    assert owned.db.getChatAllowed(-5001) is False
    assert owned.db.getChats()[0]["present"] == 0
    assert owned.db.getAdminLog(1)[0]["details"]["chat"] == "Kegelrunde"


def nowhere_near(*_):
    raise ApiTelegramException(
        "getChat",
        None,
        {"error_code": 403, "description": "Forbidden: bot was kicked"},
    )


def test_blocking_one_it_is_not_in(inside, owned):
    """Nobody told it that it was thrown out, and now it finds out"""
    owned.db.noteChat(-5001, "Kegelrunde", True)
    owned.bot.get_chat.side_effect = nowhere_near
    owned.bot.leave_chat.side_effect = nowhere_near

    answer = inside.post("/groups", chat_id=-5001, allowed=False)

    assert answer["done"] == "In „Kegelrunde“ geh i ned eine."
    assert owned.db.getChatAllowed(-5001) is False
    assert owned.db.getChats()[0]["present"] == 0


def test_allowing_one_it_has_been_in_for_long(inside, owned):
    owned.bot.get_chat.return_value = SimpleNamespace(title="Kegelrunde")

    answer = inside.post("/groups", chat_id=-5001, allowed=True)

    assert "Kegelrunde" in answer["done"]
    chat = owned.db.getChats()[0]
    assert (chat["title"], chat["present"], chat["allowed"]) == (
        "Kegelrunde",
        1,
        1,
    )
    owned.bot.leave_chat.assert_not_called()


def test_allowing_one_in_advance(inside, owned):
    owned.bot.get_chat.side_effect = nowhere_near

    inside.post("/groups", chat_id=-5001, allowed=True)

    assert owned.db.getChatAllowed(-5001) is True
    assert owned.db.getChats()[0]["present"] == 0


def test_not_getting_out_right_now(inside, owned):
    """Blocked it is, and nobody is told that the bot has left"""
    owned.db.noteChat(-5001, "Kegelrunde", True)
    owned.bot.leave_chat.side_effect = RuntimeError("timeout")
    owned.bot.get_chat.return_value = SimpleNamespace(title="Kegelrunde")

    answer = inside.post("/groups", chat_id=-5001, allowed=False)

    assert "kum grod ned aussa" in answer["done"]
    assert owned.db.getChatAllowed(-5001) is False
    assert owned.db.getChats()[0]["present"] == 1
    assert owned.db.getAdminLog(1)[0]["action"] == "gruppe"


def test_it_never_leaves_its_own(inside, owned):
    inside.post(
        "/groups",
        status=409,
        chat_id=support.LEISTUNGSCHAT_ID,
        allowed=False,
    )
    inside.post("/groups", status=400, chat_id=43, allowed=False)

    owned.bot.leave_chat.assert_not_called()


# --- log and upkeep -----------------------------------------------------


def test_the_log_and_its_filters(inside, owned):
    berta = SimpleNamespace(id=43, full_name="Berta")
    for number in range(60):
        owned.helper.log_action(berta, "message", text=str(number))
    owned.helper.log_action(None, "sendreminder")

    shown = inside.get("/log")
    assert (len(shown["entries"]), shown["more"]) == (50, True)
    assert "message" in shown["actions"]
    assert {"user_id": 43, "name": "Berta"} in shown["people"]

    rest = inside.get(f"/log?before={shown['entries'][-1]['key']}")
    assert (len(rest["entries"]), rest["more"]) == (12, False)
    only = inside.get("/log?user=0")["entries"]
    assert len(only) == 1 and "sendreminder" in only[0]["text"]
    assert len(inside.get("/log?action=konsole")["entries"]) == 1
    assert inside.get("/log?action=konsole&user=43")["entries"] == []


def test_how_it_is_doing(inside, owned):
    owned.watchdog = health.Watchdog(MagicMock(), clock=lambda: 1000)
    owned.watchdog.beats = {"polling": 995, "scheduler": 100}

    def send_backup():
        pass

    owned.scheduler.schedule.every().day.at("04:00").do(send_backup)

    shown = inside.get("/status")

    assert shown["version"]
    assert shown["health"] == [
        {"part": "polling", "seconds": 5, "fine": True},
        {"part": "scheduler", "seconds": 900, "fine": False},
    ]
    assert shown["jobs"][0]["name"] == "send_backup"
    assert shown["jobs"][0]["next"].endswith("T04:00")


def test_right_after_the_start_there_is_no_watchdog(inside):
    assert inside.get("/status")["health"] == []


def test_the_backup_is_a_database(inside, owned, tmp_path):
    answer = inside.ask("POST", "/api/owner/backup")

    file = tmp_path / "copy.sqlite"
    file.write_bytes(answer.data)
    connection = sqlite3.connect(file)
    assert connection.execute('SELECT COUNT(*) FROM "members"').fetchone()
    connection.close()
    assert "attachment" in answer.headers["Content-Disposition"]
    assert owned.db.getAdminLog(1)[0]["action"] == "backup"


def test_a_backup_that_fails(inside, owned, monkeypatch):
    broken = MagicMock(side_effect=sqlite3.OperationalError("disk full"))
    monkeypatch.setattr(owned.db, "snapshot", broken)

    inside.post("/backup", status=503)

    assert owned.db.getAdminLog(1)[0]["action"] == "konsole"
