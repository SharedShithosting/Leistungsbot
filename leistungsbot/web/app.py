# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The web server next to the polling loop, and what its pages share."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

import waitress
from flask import Flask
from flask import Response
from flask import current_app
from flask import g
from flask import jsonify
from flask import request
from telebot.apihelper import ApiTelegramException
from werkzeug.exceptions import HTTPException

from leistungsbot import leistungs_config as lc
from leistungsbot import owners
from leistungsbot.web import auth

#: How long a yes or no of telegram is good for, in seconds. Every request
#: would otherwise be one to telegram as well.
REMEMBERED = 60

#: How long the devs are left alone with an error they know, in seconds.
#: Everybody can open the app, and could bury their chat otherwise.
REPORTED = 600

#: How many answers are kept for somebody who did not get theirs, and for how
#: many seconds: as long as the page that wants it can be open
PRESSES = 20
KEPT = auth.MINI_APP_LASTS.total_seconds()

#: No request needs more, the longest is a message for the leistungschat
MAX_BODY = 64 * 1024

#: The web versions of telegram show the mini app in a frame
FRAMED_BY = "https://web.telegram.org https://*.telegram.org"

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


class Refused(Exception):
    """! A request that gets an answer, just not the one it wanted"""

    def __init__(self, text: str, status: int = 400) -> None:
        super().__init__(text)
        self.text = text
        self.status = status


class Permissions:
    """! What telegram says about somebody, remembered for a moment"""

    def __init__(self, helper, clock=time.monotonic) -> None:
        self.helper = helper
        self.clock = clock
        self.known: dict[tuple, tuple[float, bool]] = {}

    def is_admin(self, user_id: int) -> bool:
        return self.ask(self.has_permission, user_id)

    def has_permission(self, user_id: int) -> bool:
        try:
            return self.helper.user_has_permission(user_id)
        except ApiTelegramException as error:
            # what telegram says about somebody it never saw in there
            if error.error_code != 400:
                raise
            return False

    def handles_money(self, user_id: int) -> bool:
        """! An admin, or the Kassier, who need not be one"""
        return self.is_admin(user_id) or (
            self.is_member(user_id) and bot().may_handle_money(user_id)
        )

    def is_member(self, user_id: int) -> bool:
        return self.ask(self.helper.in_the_leistungschat, user_id)

    def ask(self, question, user_id: int) -> bool:
        key = (question.__name__, user_id)
        now = self.clock()
        known = self.known.get(key)
        if known and known[0] > now:
            return known[1]
        answer = bool(question(user_id))
        if len(self.known) > 1000:
            self.known.clear()
        self.known[key] = (now + REMEMBERED, answer)
        return answer

    def forget(self) -> None:
        self.known.clear()


class Presses:
    """! What came of every button, in case the answer got lost

    Without a network the page cannot tell whether something happened. It
    sends the same id again then, and gets the same answer instead of a
    second message or payment.
    """

    def __init__(self, clock=time.monotonic) -> None:
        self.clock = clock
        #: By user, then by press: until when, and the answer once there is one
        self.answers: dict[int, dict[str, tuple[float, Response | None]]] = {}
        self.lock = threading.Lock()

    def begin(self, user_id: int, press: str) -> Response | None:
        """! @returns The answer there was, `None` if it is a new one"""
        with self.lock:
            self.forget_old()
            theirs = self.answers.setdefault(user_id, {})
            if press in theirs:
                answer = theirs[press][1]
            else:
                answer = None
                done = [
                    key
                    for key, (_, known) in theirs.items()
                    if known is not None
                ]
                if len(theirs) < PRESSES or done:
                    if len(theirs) >= PRESSES:
                        del theirs[done[0]]
                    theirs[press] = (0, None)
                    return None
        if answer is None:
            raise Refused("Des laft grod nu. Probiers glei numoi.", 503)
        return answer

    def end(self, user_id: int, press: str, answer: Response) -> None:
        with self.lock:
            theirs = self.answers.setdefault(user_id, {})
            if answer.status_code >= 500:
                theirs.pop(press, None)
            else:
                theirs[press] = (self.clock() + KEPT, answer)

    def forget_old(self) -> None:
        now = self.clock()
        self.answers = {
            user_id: kept
            for user_id, theirs in self.answers.items()
            if (
                kept := {
                    press: (until, answer)
                    for press, (until, answer) in theirs.items()
                    if answer is None or until > now
                }
            )
        }


def create_app(bot) -> Flask:
    """! @param bot The `LeistungsBot` whose pages these are"""
    from leistungsbot.web import admin
    from leistungsbot.web import console
    from leistungsbot.web import miniapp

    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY
    app.extensions["leistungsbot"] = bot
    app.extensions["permissions"] = Permissions(bot.helper)
    # one at a time: pressed twice, the second has to see what the first did
    app.extensions["writing"] = threading.Lock()
    app.extensions["presses"] = Presses()
    app.extensions["reported"] = {}
    app.register_blueprint(miniapp.pages)
    app.register_blueprint(miniapp.api, url_prefix="/api")
    app.register_blueprint(admin.api, url_prefix="/api/admin")
    if owners.ids():
        app.extensions["console"] = console.Console()
        app.register_blueprint(console.pages)
        app.register_blueprint(console.api, url_prefix="/api/owner")
    app.register_error_handler(Refused, refused)
    app.register_error_handler(OverflowError, no_such_number)
    app.register_error_handler(Exception, broken)
    app.after_request(add_headers)
    app.after_request(remember_answer)
    return app


def bot():
    return current_app.extensions["leistungsbot"]


def permissions() -> Permissions:
    return current_app.extensions["permissions"]


def writing() -> threading.Lock:
    return current_app.extensions["writing"]


def refused(error: Refused):
    return jsonify(error=error.text), error.status


def no_such_number(error: OverflowError):
    """! One that is too long for the database, so nothing has it"""
    return jsonify(error="Des gibts ned."), 404


def same_press() -> Response | None:
    """! To be called once it is clear who is asking, before a change

    @returns The answer, if this very press has had one
    """
    name = request.headers.get("X-Press", "")
    if not 0 < len(name) <= 64:
        return None
    press = (g.user.id, f"{name} {request.method} {request.path}")
    answer = current_app.extensions["presses"].begin(*press)
    if answer is None:
        g.press = press
    return answer


def remember_answer(response: Response) -> Response:
    press = g.get("press")
    if press is not None:
        current_app.extensions["presses"].end(*press, response)
    return response


def broken(error: Exception):
    """! Tells the devs, and the visitor no more than that they know"""
    if isinstance(error, HTTPException):
        return jsonify(error=error.name), error.code
    logging.exception("%s %s failed", request.method, request.path)
    reported = current_app.extensions["reported"]
    kind = (request.endpoint, type(error))
    now = time.monotonic()
    if reported.get(kind, now) <= now:
        reported[kind] = now + REPORTED
        bot().helper.tell_the_devs(
            error,
            f"Web: {request.method} {request.path}",
        )
    return (
        jsonify(error="Do is wos schiefgaunga. De Devs wissn Bescheid."),
        500,
    )


def add_headers(response: Response) -> Response:
    for name, value in HEADERS.items():
        response.headers.setdefault(name, value)
    if "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = policy(
            frame_ancestors="'none'",
        )
    if request.path.startswith("/static/"):
        # a new version of the bot is a new version of these
        response.headers["Cache-Control"] = "no-cache"
    else:
        response.headers["Cache-Control"] = "no-store"
    return response


def policy(frame_ancestors: str, frames: str = "'none'") -> str:
    """! What the browser may load: our own files and telegram's script"""
    return (
        "default-src 'none'; connect-src 'self'; font-src 'self'; "
        "img-src 'self' blob: data:; "
        "script-src 'self' https://telegram.org; style-src 'self'; "
        f"frame-src {frames}; frame-ancestors {frame_ancestors}; "
        "base-uri 'none'; form-action 'none'"
    )


def value(name: str, kind: type, default=Refused):
    """! One value of the json a request came with

    @param default What to do without one. It is refused unless there is one.
    """
    body = request.get_json(silent=True)
    found = body.get(name) if isinstance(body, dict) else None
    if found is None and default is not Refused:
        return default
    # not isinstance: to python, True is a number
    if type(found) is not kind:
        raise Refused(f"{name} föht oda is foisch.")
    return found


def signed_in() -> auth.User:
    """! Who uses the mini app, which every request has to prove"""
    scheme, _, init_data = request.headers.get("Authorization", "").partition(
        " ",
    )
    user = (
        auth.mini_app_user(init_data, lc.config["bot_token"], datetime.now())
        if scheme == "tma"
        else None
    )
    if user is None:
        raise Refused("De Seitn is ogloffn. Moch s' in Telegram nei auf.", 401)
    return user


def start(bot) -> threading.Thread | None:
    """! Serves the pages in a thread, if there is an address for them"""
    if not lc.config.get("webapp_url"):
        return None
    app = create_app(bot)
    proxies = lc.config.get("web_proxies") or 0
    behind = {}
    if proxies:
        # the address of the visitor, as the outermost of our own proxies saw
        # it. Without this, what a request claims about it is thrown away.
        behind = {
            "trusted_proxy": "*",
            "trusted_proxy_count": proxies,
            "trusted_proxy_headers": {"x-forwarded-for"},
        }
    server = waitress.create_server(
        app,
        host=lc.config.get("web_host"),
        port=lc.config.get("web_port"),
        threads=6,
        ident=None,
        # flask only looks at the size after all of it has been stored
        max_request_body_size=MAX_BODY,
        **behind,
    )
    thread = threading.Thread(target=server.run, name="web", daemon=True)
    thread.app = app
    thread.server = server
    thread.start()
    return thread
