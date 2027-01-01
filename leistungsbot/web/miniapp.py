# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The part of the mini app that is for everybody.

What is about the leistungstage may be seen by whoever can talk to the bot,
like in the chat. Names, photos and quotes are for the people of the
leistungschat, and so is having an opinion.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from flask import Blueprint
from flask import Response
from flask import current_app
from flask import g
from flask import jsonify
from flask import request
from flask import send_from_directory

from leistungsbot import kriterien
from leistungsbot import leistungs_statistik
from leistungsbot.leistungs_returns import LeistungsReturnCodes
from leistungsbot.rows import Leistungstag
from leistungsbot.rows import Location
from leistungsbot.web.app import FRAMED_BY
from leistungsbot.web.app import Refused
from leistungsbot.web.app import bot
from leistungsbot.web.app import permissions
from leistungsbot.web.app import policy
from leistungsbot.web.app import same_press
from leistungsbot.web.app import signed_in
from leistungsbot.web.app import value
from leistungsbot.web.app import writing

pages = Blueprint("pages", __name__)
api = Blueprint("api", __name__)

#: What a photo is, going by its first bytes. Telegram does not say, and a
#: "photo" sent as a file may be anything.
PICTURES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"GIF8": "image/gif",
    b"RIFF": "image/webp",
}


@pages.get("/")
def page():
    response = send_from_directory(current_app.static_folder, "app.html")
    response.headers["Content-Security-Policy"] = policy(FRAMED_BY)
    return response


@api.before_request
def check_visitor():
    g.user = signed_in()
    if request.method != "GET":
        refuse_while_testing()
        return same_press()
    return None


def refuse_while_testing() -> None:
    """! Nobody in the testing mode expects anything to be real (#143)"""
    if g.user.id in bot().sandboxes:
        raise Refused(
            "Du bist im Testmodus, und do herin is ois echt. "
            "Mit /testmodus kummst aussa.",
            409,
        )


def members_only() -> None:
    if not permissions().is_member(g.user.id):
        raise Refused("Des is nur für Leit ausm Leistungschat.", 403)


def leistungstag_or_404(key: int) -> Leistungstag:
    leistungstag = db().getLeistungstag(key)
    if leistungstag is None:
        raise Refused("Den Leistungstag gibts nimma.", 404)
    return leistungstag


def location_or_404(key: int) -> Location:
    location = db().getLocationInfoByKey(key)
    if location is None:
        raise Refused("Des Lokal gibts nimma auf da Listn.", 404)
    return location


def db():
    return bot().helper.db


# ─────────────────────────────── json ────────────────────────────────


def show_location(location: Location) -> dict:
    return {
        "key": location.key,
        "name": location.name,
        "address": location.address,
        "phone": location.phone,
        "url": location.url,
        "votes": location.votes,
        "visited": location.visited,
        "closed_down": location.closed_down,
    }


def show_leistungstag(leistungstag: Leistungstag) -> dict:
    location = db().getLocationInfoByKey(leistungstag.location)
    average, count = db().getLocationRating(leistungstag.location)
    return {
        "key": leistungstag.key,
        "title": bot().helper.title_of(leistungstag),
        "type": int(leistungstag.type),
        "date": leistungstag.date.isoformat(),
        "closed": leistungstag.closed,
        "reserved": leistungstag.reserved,
        "location": show_location(location),
        "rating": average if count else None,
        "ratings": count,
    }


# ───────────────────────────── everybody ──────────────────────────────


@api.get("/me")
def me():
    return jsonify(
        name=g.user.full_name,
        admin=permissions().is_admin(g.user.id),
        member=permissions().is_member(g.user.id),
        money=permissions().handles_money(g.user.id),
        testing=g.user.id in bot().sandboxes,
        criteria=kriterien.criteria(),
        best=kriterien.BEST,
    )


@api.get("/next")
def coming_up():
    """! What is still to come, soonest first"""
    member = permissions().is_member(g.user.id)
    found = []
    for leistungstag in reversed(db().getLeistungsTags()):
        if leistungstag.date < date.today():
            continue
        shown = show_leistungstag(leistungstag)
        if member:
            shown["coming"] = [
                person["name"]
                for person in db().getAttendance(leistungstag.key)
                if person["came"]
            ]
        found.append(shown)
    return jsonify(found)


@api.get("/history")
def history():
    """! Every leistungstag so far, the last one first"""
    past = leistungs_statistik.visits(
        db(),
        today=date.today(),
    )
    return jsonify(
        [
            {
                "key": visit.key,
                "name": visit.name,
                "date": visit.date.isoformat(),
                "type": visit.type,
                "rating": visit.rating,
            }
            for visit in reversed(past)
        ],
    )


@api.get("/leistungstage/<int:key>")
def leistungstag(key: int):
    found = leistungstag_or_404(key)
    shown = show_leistungstag(found)
    criteria = db().getCriteriaRatings(found.location)
    shown["criteria"] = [
        {"name": name, "rating": criteria[name][0]}
        for name in kriterien.in_order(criteria)
    ]
    member = permissions().is_member(g.user.id)
    shown["may_rate"] = (
        member
        and found.date <= date.today()
        and not db().hasRated(found.location, g.user.id)
    )
    if member:
        shown["people"] = [
            person["name"]
            for person in db().getAttendance(key)
            if person["came"]
        ]
        shown["photos"] = [
            {"key": photo["key"], "kind": photo["kind"]}
            for photo in db().getPhotos(key)
        ]
        shown["quotes"] = [
            {"text": quote["text"], "name": quote["name"]}
            for quote in db().getQuotes(key)
        ]
    return jsonify(shown)


@api.post("/leistungstage/<int:key>/rating")
def rate(key: int):
    members_only()
    found = leistungstag_or_404(key)
    if found.date > date.today():
        raise Refused("Do woan ma jo nu goa ned.")
    given = value("ratings", dict)
    if (
        not given
        or not set(given) <= set(kriterien.criteria())
        or not all(
            type(moons) is int and 1 <= moons <= kriterien.BEST
            for moons in given.values()
        )
    ):
        raise Refused("De Bewertung versteh i ned.")
    db().rememberMember(g.user.id, g.user.full_name)
    try:
        db().rateByCriteria(found.location, g.user.id, given)
    except sqlite3.IntegrityError:
        raise Refused("Du host eh scho obgstimmt.", 409) from None
    return jsonify(done="Danke, is notiert!")


@api.get("/photos/<int:key>")
def photo(key: int):
    members_only()
    found = db().getPhoto(key)
    if found is None:
        raise Refused("Des Foto gibts nimma.", 404)
    telegram = bot().bot
    content = telegram.download_file(
        telegram.get_file(found["file_id"]).file_path,
    )
    for start, kind in PICTURES.items():
        if content.startswith(start):
            return Response(content, mimetype=kind)
    raise Refused("Des is ka Büdl, des da Browser kennt.", 415)


@api.get("/locations")
def locations():
    """! The list of places to go to, most wanted first"""
    mine = db().getVotedLocations(g.user.id)
    return jsonify(
        [
            {**show_location(location), "mine": location.key in mine}
            for location in db().getWishlist()
        ],
    )


@api.post("/locations/<int:key>/vote")
def vote(key: int):
    members_only()
    location_or_404(key)
    member = db().rememberMember(g.user.id, g.user.full_name)
    mine = db().toggleLocationVote(key, member)
    return jsonify(mine=mine, votes=db().getLocationVotes(key))


@api.get("/places")
def places():
    """! Asks google"""
    members_only()
    query = request.args.get("q", "").strip()[:200]
    if not query:
        raise Refused("Noch wos soi i suachn?")
    return jsonify(
        [
            {
                "place_id": place["place_id"],
                "name": place["name"],
                "address": place.get("formatted_address", ""),
            }
            for place in bot().helper.google.findPlace(query)
        ],
    )


@api.post("/locations")
def add_location():
    members_only()
    place_id = value("place_id", str)[:300]
    # the name as google knows it, the browser may say anything
    name = bot().helper.google.getPlaceInfo(place_id).get("name")
    if not name:
        raise Refused("Des kennt Google ned.")
    with writing():
        result = db().addLocation(place_id, name, g.user.id)
    if result == LeistungsReturnCodes.DB_DUPLICATE:
        raise Refused("Des isch scho drin, du deppata!", 409)
    return jsonify(done=f"Passt, {name} is jetzt auf da Listn!")


@api.get("/statistik")
def statistik():
    year = request.args.get("year", type=int)
    if year is not None and not 1000 <= year <= 9999:
        raise Refused("Soi des a Joahr sei?")
    stats = leistungs_statistik.collect(db(), year)
    attendance = stats.attendance
    shown = {
        "total": stats.total,
        "locations": stats.locations,
        "by_year": stats.by_year,
        "by_type": {
            leistungs_statistik.TYPES.get(type, "sonstige"): count
            for type, count in stats.by_type.items()
        },
        "top": [vars(location) for location in stats.top_locations],
        "best": {
            name: vars(location)
            for name, location in stats.best_by_criterion.items()
        },
        "average": attendance.average if attendance.leistungstage else None,
    }
    # who goes drinking how often is for the group
    if permissions().is_member(g.user.id):
        shown["regulars"] = attendance.regulars
    return jsonify(shown)
