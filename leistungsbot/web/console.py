# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The owner console: the bot itself, for whoever runs it, in any browser.

Nothing of telegram is in between here. Whoever logs in proves with
telegram's login widget who they are, and gets a session. Every request
after that needs the session of an owner, and every change the token of that
session as well, which no other website can know.
"""

from __future__ import annotations

import ipaddress
import logging
import secrets
import sqlite3
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from pathlib import Path

from flask import Blueprint
from flask import Response
from flask import current_app
from flask import g
from flask import jsonify
from flask import request
from flask import send_from_directory
from telebot.apihelper import ApiTelegramException

from leistungsbot import _version
from leistungsbot import adminlog
from leistungsbot import health
from leistungsbot import leistungs_config as lc
from leistungsbot import owners
from leistungsbot.handlers.gruppen import is_in_there
from leistungsbot.handlers.gruppen import own_chats
from leistungsbot.verein import Role
from leistungsbot.web import auth
from leistungsbot.web.app import Refused
from leistungsbot.web.app import bot
from leistungsbot.web.app import permissions
from leistungsbot.web.app import policy
from leistungsbot.web.app import value

pages = Blueprint("owner_pages", __name__)
api = Blueprint("owner", __name__)

#: `__Host-` keeps the browser from taking it from anywhere else
COOKIE = "__Host-leistungsbot"
#: How long somebody stays logged in, in seconds
SESSION = 2 * 60 * 60
#: How often an address may try to log in within `WINDOW` seconds
ATTEMPTS = 10
WINDOW = 300
#: Entries of the admin log at once
PAGE = 50
#: The ids telegram gives to chats and people fit into 52 bits
LARGEST_ID = 2**52


@dataclass
class Session:
    user: auth.User
    until: float
    csrf: str = field(default_factory=secrets.token_urlsafe)


class Console:
    """! Who is logged in, and who has tried. A restart forgets both."""

    def __init__(self, clock=time.monotonic) -> None:
        self.clock = clock
        self.lock = threading.Lock()
        self.sessions: dict[str, Session] = {}
        self.used: dict[str, float] = {}
        self.attempts: dict[str, deque] = {}

    def may_try(self, address: str) -> bool:
        now = self.clock()
        with self.lock:
            self.attempts = {
                known: tries
                for known, tries in self.attempts.items()
                if tries[-1] > now - WINDOW
            }
            tries = self.attempts.setdefault(address, deque(maxlen=ATTEMPTS))
            if len(tries) == ATTEMPTS and tries[0] > now - WINDOW:
                return False
            tries.append(now)
            return True

    def use(self, proof: str) -> bool:
        """! @returns `False` if somebody has logged in with it before"""
        now = self.clock()
        with self.lock:
            self.used = {k: v for k, v in self.used.items() if v > now}
            if proof in self.used:
                return False
            lasts = auth.LOGIN_LASTS + auth.CLOCK_SKEW
            self.used[proof] = now + lasts.total_seconds()
            return True

    def open(self, user: auth.User) -> str:
        """! @returns What goes into the cookie"""
        now = self.clock()
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.sessions = {
                key: session
                for key, session in self.sessions.items()
                if session.until > now
            }
            self.sessions[token] = Session(user, now + SESSION)
        return token

    def session(self, token: str) -> Session | None:
        session = self.sessions.get(token)
        if session is None or session.until <= self.clock():
            return None
        return session

    def close(self, token: str) -> None:
        with self.lock:
            self.sessions.pop(token, None)


def console() -> Console:
    return current_app.extensions["console"]


def db():
    return bot().helper.db


# ─────────────────────────────── who gets in ─────────────────────────────


@pages.before_request
def check_network() -> None:
    networks = lc.config.get("console_networks")
    if not networks:
        return
    try:
        address = ipaddress.ip_address(request.remote_addr or "")
    except ValueError:
        address = None
    # an ipv4 address on a socket that does both
    address = getattr(address, "ipv4_mapped", None) or address
    if address is None or not any(address in network for network in networks):
        raise Refused("Vo do aus geht de Konsole ned.", 403)


@api.before_request
def check_owner() -> None:
    """! Before anything else, for every single request"""
    check_network()
    if request.endpoint in ("owner.widget", "owner.login"):
        return
    session = console().session(request.cookies.get(COOKIE, ""))
    if session is None:
        raise Refused("Du bist ned augmödt.", 401)
    # again: somebody may have stopped being one
    if session.user.id not in owners.ids():
        raise Refused("De Konsole is nur fia de Owner.", 403)
    if request.method != "GET" and not secrets.compare_digest(
        request.headers.get("X-CSRF-Token", "").encode(),
        session.csrf.encode(),
    ):
        raise Refused("De Seitn is z'oid. Lods' nei.", 403)
    g.session = session
    g.user = session.user


@pages.get("/owner")
@pages.get("/owner/login")
def page():
    """! No data in there, the page asks for that once somebody is in"""
    response = send_from_directory(current_app.static_folder, "owner.html")
    response.headers["Content-Security-Policy"] = policy(
        frame_ancestors="'none'",
        frames="https://oauth.telegram.org",
    )
    return response


@api.get("/widget")
def widget():
    """! What the login button needs to know"""
    return jsonify(bot=bot().bot.user.username)


@api.post("/login")
def login():
    if not console().may_try(request.remote_addr or ""):
        raise Refused("Des woan zvü Versuche. Woat a poa Minutn.", 429)
    signed = request.get_json(silent=True)
    user = auth.widget_user(signed, lc.config["bot_token"], datetime.now())
    if user is None:
        raise Refused("De Anmeldung is ned echt oda scho ogloffn.", 401)
    if user.id not in owners.ids():
        logging.warning("%s is no owner and tried to log in", user.id)
        raise Refused("De Konsole is nur fia de Owner.", 403)
    if not console().use(signed["hash"]):
        raise Refused("De Anmeldung is scho amoi verwendt wordn.", 401)
    bot().helper.log_action(user, adminlog.LOGIN, address=request.remote_addr)
    response = jsonify(done="Servus!")
    response.set_cookie(
        COOKIE,
        console().open(user),
        max_age=SESSION,
        path="/",
        secure=True,
        httponly=True,
        samesite="Strict",
    )
    return response


@api.post("/logout")
def logout():
    console().close(request.cookies.get(COOKIE, ""))
    response = jsonify(done="Pfiat di!")
    response.delete_cookie(
        COOKIE,
        path="/",
        secure=True,
        httponly=True,
        samesite="Strict",
    )
    return response


@api.get("/me")
def me():
    return jsonify(name=g.user.full_name, csrf=g.session.csrf)


# ───────────────────────────────── people ────────────────────────────────


def when(at: datetime | None) -> str | None:
    return at.isoformat(timespec="minutes") if at else None


def chat_admins() -> dict[int, str] | None:
    """! The ones telegram knows, `None` if it does not say"""
    try:
        found = bot().bot.get_chat_administrators(
            lc.config["leistungschat_id"],
        )
    except Exception:
        logging.warning("could not list the admins", exc_info=True)
        return None
    return {
        admin.user.id: admin.user.full_name
        for admin in found
        if not admin.user.is_bot
    }


@api.get("/people")
def people():
    """! Everybody the bot knows, and everybody with a say in it"""
    admins = chat_admins()
    decided = db().getAccessList()
    holders = {role: db().getRoleHolders(role) for role in Role}
    known = {
        one["user_id"]: {
            "user_id": one["user_id"],
            "name": one["name"],
            "joined": when(one["joined"]),
            "left": when(one["left"]),
            "last_seen": when(one["last_seen"]),
            "ratings": one["ratings"],
            "votes": one["votes"],
            "roles": [
                role.title for role in Role if one["key"] in holders[role]
            ],
        }
        for one in db().getUserOverview()
    }
    others = {user_id: f"#{user_id}" for user_id in [*decided, *owners.ids()]}
    others |= admins or {}
    for user_id, name in others.items():
        known.setdefault(user_id, {"user_id": user_id, "name": name})
    return jsonify(
        [
            {
                **person,
                "owner": user_id in owners.ids(),
                "chat_admin": None if admins is None else user_id in admins,
                "decided": decided.get(user_id),
            }
            for user_id, person in known.items()
        ],
    )


DECISIONS = {"grant": True, "revoke": False, "telegram": None}


@api.post("/people/<int:user_id>/access")
def access(user_id: int):
    """! Whether somebody is an admin for the bot, whatever telegram says"""
    decision = value("admin", str)
    if decision not in DECISIONS or not 0 < user_id < LARGEST_ID:
        raise Refused("Des geht ned.")
    db().setAccess(user_id, DECISIONS[decision])
    permissions().forget()
    names = {one["user_id"]: one["name"] for one in db().getUserOverview()}
    name = names.get(user_id) or f"#{user_id}"
    bot().helper.log_action(
        g.user,
        adminlog.ACCESS,
        member=name,
        admin=decision,
    )
    bot().update_menu(user_id)
    return jsonify(
        done={
            "grant": f"{name} derf jetzt ois wos a Admin derf.",
            "revoke": f"{name} derf nix mehr wos a Admin derf.",
            "telegram": f"Fia {name} güt wieda, wos in Telegram steht.",
        }[decision],
    )


# ───────────────────────────────── groups ────────────────────────────────


@api.get("/groups")
def groups():
    """! The configured ones first, which is where it always stays"""
    own = own_chats()
    known = {str(chat["chat_id"]): chat for chat in db().getChats()}
    shown = [
        {
            "chat_id": chat_id,
            "title": known.get(chat_id, {}).get("title") or purpose,
            "purpose": purpose,
            # whoever set it up has put it there
            "present": bool(known.get(chat_id, {}).get("present", True)),
            "allowed": True,
        }
        for chat_id, purpose in own.items()
    ]
    shown += [
        {
            "chat_id": chat_id,
            "title": chat["title"],
            "purpose": None,
            "present": bool(chat["present"]),
            "allowed": (
                None if chat["allowed"] is None else bool(chat["allowed"])
            ),
        }
        for chat_id, chat in known.items()
        if chat_id not in own
    ]
    return jsonify(mode=lc.config.get("group_mode"), groups=shown)


@api.post("/groups")
def decide_group():
    """! Lets it into a group, or makes it leave and stay away"""
    chat_id = value("chat_id", int)
    allowed = value("allowed", bool)
    if not -LARGEST_ID < chat_id < 0:
        raise Refused("De Id vo ana Gruppn is negativ.")
    if str(chat_id) in own_chats():
        raise Refused("De steht in da Konfiguration, do bleib i.", 409)
    title = look_up(chat_id)
    db().setChatAllowed(chat_id, allowed)
    left = None
    if not allowed:
        left = leave(chat_id, title)
    bot().helper.log_action(
        g.user,
        adminlog.GROUP,
        chat=title,
        allowed=allowed,
        left=left,
    )
    if allowed:
        return jsonify(done=f"In „{title}“ derf i sei.")
    return jsonify(
        done={
            True: f"Aus „{title}“ bin i gaunga.",
            False: f"„{title}“ is gsperrt, oba i kum grod ned aussa. "
            "Probiers glei numoi.",
            None: f"In „{title}“ geh i ned eine.",
        }[left],
    )


def look_up(chat_id: int) -> str:
    """! Writes down what telegram knows about a chat

    Nobody tells the bot about the ones it was in before it kept a list, or
    what happened while it was not running.

    @returns The title, or the id if there is none
    """
    known = {chat["chat_id"]: chat["title"] for chat in db().getChats()}
    title = known.get(chat_id) or str(chat_id)
    present = False
    try:
        title = bot().bot.get_chat(chat_id).title or title
        present = is_in_there(
            bot().bot.get_chat_member(chat_id, bot().bot.user.id),
        )
    except ApiTelegramException as error:
        # it is not in there, so telegram does not say anything
        if error.error_code not in (400, 403):
            raise
    db().noteChat(chat_id, title, present)
    return title


def leave(chat_id: int, title: str) -> bool | None:
    """! @returns Whether it has left, `None` if it was not in there"""
    try:
        bot().bot.leave_chat(chat_id)
    except ApiTelegramException as error:
        if error.error_code in (400, 403):
            db().noteChat(chat_id, title, False)
            return None
        logging.warning("could not leave %s", chat_id, exc_info=True)
        return False
    except Exception:
        logging.warning("could not leave %s", chat_id, exc_info=True)
        return False
    db().noteChat(chat_id, title, False)
    return True


# ────────────────────────────── log, upkeep ──────────────────────────────


@api.get("/log")
def log():
    entries = db().getAdminLog(
        PAGE,
        request.args.get("action") or None,
        request.args.get("user", type=int),
        request.args.get("before", type=int),
    )
    return jsonify(
        entries=[
            {
                "key": entry["key"],
                "text": adminlog.describe(entry, bot().helper.dateformat),
            }
            for entry in entries
        ],
        more=len(entries) == PAGE,
        **db().getAdminLogFilters(),
    )


def signs_of_life() -> list[dict]:
    """! How long ago the two threads that matter have reported in"""
    watchdog = bot().watchdog
    if watchdog is None:
        return []
    now = watchdog.clock()
    return [
        {
            "part": part,
            "seconds": round(now - beat),
            "fine": now - beat <= health.MAX_AGE,
        }
        for part, beat in watchdog.beats.items()
    ]


@api.get("/status")
def status():
    jobs = bot().scheduler.schedule.get_jobs()
    return jsonify(
        version=_version.__version__,
        health=signs_of_life(),
        jobs=[
            {
                "name": job.job_func.__name__,
                "next": when(job.next_run),
                "last": when(job.last_run),
            }
            for job in sorted(jobs, key=lambda job: job.next_run)
        ],
    )


@api.post("/backup")
def backup():
    """! The database as a download. A POST, no link may set it off."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            copy = db().snapshot(Path(folder) / "backup.sqlite")
        except sqlite3.Error as error:
            raise Refused("De Datenbank losst si ned kopiern.", 503) from error
        content = copy.read_bytes()
    bot().helper.log_action(g.user, "backup", download=True)
    name = f"leistungsbot-{datetime.now():%Y-%m-%d}.sqlite"
    return Response(
        content,
        mimetype="application/vnd.sqlite3",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
