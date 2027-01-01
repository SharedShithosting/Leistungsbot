# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The part of the mini app that is for the admins of the leistungschat.

The actions themselves are in `leistungsbot.actions`, the same ones the chat
commands use.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from flask import Blueprint
from flask import g
from flask import jsonify
from flask import request

from leistungsbot import actions
from leistungsbot import adminlog
from leistungsbot import beitrag
from leistungsbot.google_place import Openness
from leistungsbot.rows import LeistungsTyp
from leistungsbot.web.app import Refused
from leistungsbot.web.app import bot
from leistungsbot.web.app import permissions
from leistungsbot.web.app import same_press
from leistungsbot.web.app import signed_in
from leistungsbot.web.app import value
from leistungsbot.web.app import writing
from leistungsbot.web.miniapp import db
from leistungsbot.web.miniapp import leistungstag_or_404
from leistungsbot.web.miniapp import location_or_404
from leistungsbot.web.miniapp import refuse_while_testing
from leistungsbot.web.miniapp import show_leistungstag
from leistungsbot.web.miniapp import show_location

api = Blueprint("admin", __name__)

#: What the Kassier may do as well
MONEY = {"admin.fees", "admin.pay", "admin.take_back"}

#: The kinds a poll can be made for. The Jahresleistungstag has a vote of its
#: own, see `handlers.jahres`.
KINDS = (LeistungsTyp.NORMAL, LeistungsTyp.KONKURENZ, LeistungsTyp.ZUSATZ)
#: How many leistungstage can still be worked on
LATEST = 10
#: What telegram takes in one message
LONGEST = 4096

HOURS = {
    Openness.OPEN: None,
    Openness.CLOSED: "I glaub ned, dass de offn hom.",
    Openness.SHORT: "De hom do nimma long offn.",
    Openness.UNKNOWN: "I was ned, ob de offn hom.",
}
STATUS = {
    "CLOSED_TEMPORARILY": "De hom vorübergehend zua.",
    "CLOSED_PERMANENTLY": "De hom fia immer zuagsperrt.",
}


@api.before_request
def check_admin():
    """! Before anything else, for every single request"""
    g.user = signed_in()
    allowed = (
        permissions().handles_money
        if request.endpoint in MONEY
        else permissions().is_admin
    )
    if not allowed(g.user.id):
        raise Refused("Diese Funktion ist nicht für den Pöbel gedacht.", 403)
    if request.method != "GET":
        refuse_while_testing()
        return same_press()
    return None


# ───────────────────────────── leistungstage ─────────────────────────────


@api.get("/leistungstage")
def leistungstage():
    """! The ones somebody may still want to do something about"""
    return jsonify(
        [
            show_leistungstag(leistungstag)
            for leistungstag in db().getLeistungsTags(max_results=LATEST)
        ],
    )


def wanted_date(text: str) -> date:
    try:
        when = date.fromisoformat(text)
    except ValueError:
        raise Refused("Soi des a Datum sei?") from None
    if when < date.today():
        raise Refused("Des is scho vorbei.")
    return when


@api.get("/check")
def check():
    """! What speaks against a date, before a poll is published"""
    try:
        key = int(request.args.get("location", ""))
        kind = int(request.args.get("type", ""))
    except ValueError:
        raise Refused("Wo, wann und wos?") from None
    location = location_or_404(key)
    when = wanted_date(request.args.get("date", ""))
    warnings = []
    if when.weekday() != 1 and kind != LeistungsTyp.ZUSATZ:
        warnings.append("Blasphemie, des is ka Dienstag!")
    if location.visited:
        warnings.append("Do woan ma schomoi.")
    google = bot().helper.google
    hours = ""
    try:
        status = google.getBusinessStatus(location.place_id)
        if status in STATUS:
            warnings.append(STATUS[status])
        openness, hours = bot().helper.check_open_hours(location.name, when)
    except Exception:
        # google having a bad day is no reason not to go out
        openness = Openness.UNKNOWN
    if HOURS[openness]:
        warnings.append(HOURS[openness])
    return jsonify(warnings=warnings, hours=hours)


@api.post("/leistungstage")
def publish():
    kind = value("type", int)
    if kind not in {int(k) for k in KINDS}:
        raise Refused("So an Leistungstag gibts ned.")
    location = location_or_404(value("location", int))
    when = wanted_date(value("date", str))
    with writing():
        if any(
            other.location == location.key
            for other in db().getLeistungstageByDate(when)
        ):
            raise Refused("Den gibts an dem Tog scho.", 409)
        actions.publish(
            bot().helper,
            g.user,
            location.name,
            LeistungsTyp(kind),
            when,
        )
    return jsonify(done="Hauma so veröffentlicht")


@api.post("/leistungstage/<int:key>/close")
def close(key: int):
    sneaky = value("sneaky", bool, False)
    with writing():
        leistungstag = leistungstag_or_404(key)
        if leistungstag.closed:
            raise Refused("De Poll is scho zua.", 409)
        actions.close(bot().helper, g.user, leistungstag, sneaky)
    return jsonify(done="De Poll is zua.")


@api.post("/leistungstage/<int:key>/remind")
def remind(key: int):
    if not actions.remind(bot().helper, g.user, leistungstag_or_404(key)):
        raise Refused("Do hom scho olle obgstimmt.", 409)
    return jsonify(done="Da Reminder is draußen!")


@api.post("/leistungstage/<int:key>/location")
def switch_location(key: int):
    with writing():
        leistungstag = leistungstag_or_404(key)
        location = location_or_404(value("location", int))
        if location.key == leistungstag.location:
            raise Refused("Do gemma eh scho hi.", 409)
        actions.switch_location(bot().helper, g.user, leistungstag, location)
    return jsonify(done=f"Ok, donn gemma ins {location.name}.")


@api.delete("/leistungstage/<int:key>")
def purge(key: int):
    with writing():
        deleted = actions.purge(
            bot().helper,
            g.user,
            leistungstag_or_404(key),
        )
    return jsonify(
        done=(
            "Zack und weg ises."
            if deleted
            else "Weg ises. De Nachrichtn muast leida manuell löschen."
        ),
    )


@api.get("/leistungstage/<int:key>/attendance")
def attendance(key: int):
    leistungstag_or_404(key)
    return jsonify(
        [
            {
                "key": person["key"],
                "name": person["name"],
                "coming": bool(person["coming"]),
                "came": bool(person["came"]),
            }
            for person in db().getAttendance(key)
        ],
    )


@api.post("/leistungstage/<int:key>/attendance")
def set_attendance(key: int):
    """! Takes the keys of everybody who was there, in `came`"""
    came = value("came", list)
    with writing():
        leistungstag = leistungstag_or_404(key)
        people = {p["key"]: bool(p["came"]) for p in db().getAttendance(key)}
        if not all(type(k) is int and k in people for k in came):
            raise Refused("Den kenn i ned.")
        for person, was_there in people.items():
            if was_there != (person in came):
                db().setAttended(key, person, not was_there)
        actions.log_attendance(bot().helper, g.user, leistungstag)
    return jsonify(done="Passt, is notiert.")


# ─────────────────────────────── locations ───────────────────────────────


@api.get("/locations")
def locations():
    """! Every one, a switcheroo may go to where we have been"""
    return jsonify([show_location(place) for place in db().getLocations()])


@api.delete("/locations/<int:key>")
def remove_location(key: int):
    location = location_or_404(key)
    try:
        actions.remove_location(bot().helper, g.user, location.name)
    except sqlite3.IntegrityError:
        raise Refused(
            "De kaun i ned löschen, do hängen nu Leistungstage, "
            "Bewertungen oda a Jahreswahl drau.",
            409,
        ) from None
    return jsonify(done="Hab de location murz destroyed!")


# ─────────────────────────────── the rest ────────────────────────────────


@api.post("/message")
def message():
    text = value("text", str).strip()
    if not text or len(text) > LONGEST:
        raise Refused(f"A Nochricht hot 1 bis {LONGEST} Zeichn.")
    key = value("leistungstag", int, None)
    leistungstag = None if key is None else leistungstag_or_404(key)
    with writing():
        actions.send_message(bot().helper, g.user, text, leistungstag)
    return jsonify(done="Is draußen!")


@api.post("/backup")
def backup():
    """! Into the private chat of whoever asked"""
    actions.backup(bot().helper, g.user, g.user.id)
    return jsonify(done="Des Backup is in unsam Chat.")


@api.get("/log")
def log():
    return jsonify(
        [
            adminlog.describe(entry, bot().helper.dateformat)
            for entry in db().getAdminLog(50)
        ],
    )


# ────────────────────────────── membership fees ──────────────────────────


def wanted_year(year) -> int:
    if type(year) is not int or not 2000 <= year <= date.today().year + 1:
        raise Refused("Soi des a Joahr sei?")
    return year


@api.get("/fees")
def fees():
    year = wanted_year(
        request.args.get("year", date.today().year, type=int),
    )
    fee = beitrag.fee()
    if fee is None:
        return jsonify(fee=None)
    paid = db().getPaid(year)
    return jsonify(
        fee=beitrag.euros(fee),
        year=year,
        total=beitrag.euros(sum(paid.values())),
        members=[
            {
                "key": member["key"],
                "name": member["name"],
                "paid": beitrag.euros(paid.get(member["key"], 0)),
                "missing": (
                    beitrag.euros(fee - paid.get(member["key"], 0))
                    if paid.get(member["key"], 0) < fee
                    else None
                ),
            }
            for member in db().getMembers()
        ],
    )


@api.post("/fees")
def pay():
    year = wanted_year(value("year", int))
    member = db().getMember(value("member", int))
    if beitrag.fee() is None or member is None or member["left"]:
        raise Refused("Des geht ned.")
    amount = value("amount", str, "")
    cents = beitrag.to_cents(amount)
    if amount and not cents:
        raise Refused("Soi des a Betrag sei?")
    with writing():
        payment = actions.record_payment(
            bot().helper,
            g.user,
            member["key"],
            year,
            cents,
        )
    if payment is None:
        raise Refused(f"Fia {year} is scho ois zoiht.", 409)
    return jsonify(
        done=f"{beitrag.euros(payment[1])} san aufgschriebn.",
        payment=payment[0],
    )


@api.delete("/fees/<int:key>")
def take_back(key: int):
    if actions.take_back_payment(bot().helper, g.user, key) is None:
        raise Refused("De Zahlung gibts nimma.", 404)
    return jsonify(done="De Zahlung is zruckgnumma.")
