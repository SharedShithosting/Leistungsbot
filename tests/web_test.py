# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The mini app, over http and on a real database."""

from __future__ import annotations

from datetime import date
from datetime import datetime
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from flask import Response
from telebot.apihelper import ApiTelegramException

from leistungsbot import leistungs_config as lc
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.google_place import Openness
from leistungsbot.web.app import KEPT
from leistungsbot.web.app import PRESSES
from leistungsbot.web.app import REMEMBERED
from leistungsbot.web.app import Permissions
from leistungsbot.web.app import Presses
from leistungsbot.web.app import Refused
from leistungsbot.web.app import create_app
from tests import support
from tests.web_auth_test import init_data

ME = support.ADMIN_USER_ID
TODAY = date.today()
#: A tuesday that is still to come
TUESDAY = TODAY + timedelta(days=(1 - TODAY.weekday()) % 7 + 7)


class Browser:
    """The page, as far as the server can tell"""

    def __init__(self, live):
        self.app = create_app(live)
        self.client = self.app.test_client()
        self.proof = "tma " + init_data(when=datetime.now())
        self.press = None

    def ask(self, method, path, **json):
        return self.client.open(
            path,
            method=method,
            json=json or None,
            headers={
                "Authorization": self.proof,
                **({"X-Press": self.press} if self.press else {}),
            },
        )

    def get(self, path, status=200):
        answer = self.ask("GET", path)
        assert answer.status_code == status, answer.json
        return answer.json

    def post(self, path, status=200, **json):
        answer = self.ask("POST", path, **json)
        assert answer.status_code == status, answer.json
        return answer.json

    def delete(self, path, status=200):
        answer = self.ask("DELETE", path)
        assert answer.status_code == status, answer.json
        return answer.json


@pytest.fixture
def pubs(live):
    live.db.addLocation("place-a", "Bar A")
    live.db.addLocation("place-b", "Bar B")
    live.db.addLocation("place-c", "Bar C")
    # yesterday in Bar A, and a poll that is open for Bar B
    yesterday = TODAY - timedelta(days=1)
    live.db.addLeistungsTag(yesterday, "Bar A", 1, 2, 1, "old")
    live.db.closeLeistungstag(1)
    live.db.addLeistungsTag(TUESDAY, "Bar B", 555, 554, 1, "new")
    live.db.recordVote("old", ME, "Alma", True)
    live.db.recordVote("new", ME, "Alma", True)
    live.db.recordVote("new", 43, "Berta", False)
    live.helper.google.getBusinessStatus.return_value = "OPERATIONAL"
    live.outbox.clear()
    return live


@pytest.fixture
def web(pubs):
    return Browser(pubs)


def log(live):
    return [entry["action"] for entry in live.db.getAdminLog(10)]


# --- who gets in --------------------------------------------------------


def api_routes(web):
    for rule in web.app.url_map.iter_rules():
        if rule.rule.startswith("/api"):
            path = rule.rule.replace("<int:key>", "1")
            for method in rule.methods & {"GET", "POST", "DELETE", "PUT"}:
                yield method, path


def test_nothing_without_telegrams_signature(web):
    web.proof = "tma " + init_data(token="1:OTHER", when=datetime.now())

    answers = {
        (method, path): web.ask(method, path).status_code
        for method, path in api_routes(web)
    }

    assert len(answers) > 20
    assert set(answers.values()) == {401}


@pytest.mark.parametrize("proof", ["", "tma", "tma ", "Bearer abc"])
def test_nothing_without_a_proof_at_all(web, proof):
    web.proof = proof

    web.get("/api/me", status=401)


def test_nothing_with_an_old_one(web):
    web.proof = "tma " + init_data(when=datetime.now() - timedelta(days=2))

    web.get("/api/me", status=401)


def test_every_admin_route_is_for_admins(web, pubs):
    pubs.plebs.add(ME)
    before = pubs.db.dump().splitlines()[4:]

    answers = {
        (method, path): web.ask(method, path).status_code
        for method, path in api_routes(web)
        if path.startswith("/api/admin")
    }

    assert len(answers) > 12
    assert set(answers.values()) == {403}
    assert pubs.db.dump().splitlines()[4:] == before
    assert {name for name, *_ in pubs.outbox} == {"get_chat_member"}


def test_the_kassier_sees_the_fees_and_nothing_else(
    web,
    pubs,
    monkeypatch,
):
    monkeypatch.setitem(lc.config, "membership_fee", "20")
    monkeypatch.setattr(pubs, "may_handle_money", lambda user: True)
    pubs.plebs.add(ME)

    assert web.get("/api/admin/fees")["fee"] == "20,00 €"
    web.get("/api/admin/log", status=403)


def test_telegram_is_not_asked_every_time(web, pubs):
    web.get("/api/admin/log")
    web.get("/api/admin/log")

    assert [name for name, *_ in pubs.outbox] == ["get_chat_member"]


def test_an_answer_is_not_good_forever():
    now = [0.0]
    helper = MagicMock()
    helper.user_has_permission.__name__ = "user_has_permission"
    helper.user_has_permission.side_effect = [True, False]
    permissions = Permissions(helper, clock=lambda: now[0])

    assert permissions.is_admin(ME)
    now[0] = REMEMBERED - 1
    assert permissions.is_admin(ME)
    now[0] = REMEMBERED + 1
    assert not permissions.is_admin(ME)


def test_a_stranger_has_no_say_and_sees_no_names(web, pubs):
    pubs.strangers.add(ME)

    assert web.get("/api/me")["member"] is False
    assert "coming" not in web.get("/api/next")[0]
    shown = web.get("/api/leistungstage/1")
    assert not {"people", "photos", "quotes"} & set(shown)
    assert shown["may_rate"] is False
    assert "regulars" not in web.get("/api/statistik")
    web.post("/api/locations/3/vote", status=403)
    web.post("/api/locations", status=403, place_id="x")
    web.post("/api/leistungstage/1/rating", status=403, ratings={})
    web.get("/api/places?q=bar", status=403)
    web.get("/api/photos/1", status=403)
    assert len(pubs.db.getMembers()) == 2


def test_somebody_telegram_never_saw_is_nobody(web, pubs):
    pubs.bot.get_chat_member.side_effect = ApiTelegramException(
        "getChatMember",
        None,
        {"error_code": 400, "description": "Bad Request: user not found"},
    )

    shown = web.get("/api/me")

    assert (shown["admin"], shown["member"], shown["money"]) == (False,) * 3
    web.get("/api/admin/log", status=403)
    web.get("/api/admin/fees", status=403)
    # once as an admin and once as a member, and that is remembered
    assert pubs.bot.get_chat_member.call_count == 2


def test_telegram_being_down_is_no_yes(web, pubs):
    pubs.bot.get_chat_member.side_effect = ApiTelegramException(
        "getChatMember",
        None,
        {"error_code": 502, "description": "Bad Gateway"},
    )

    web.get("/api/admin/log", status=500)


def test_in_the_testing_mode_nothing_real_happens(web, pubs):
    pubs.sandboxes[ME] = MagicMock()

    assert web.get("/api/me")["testing"] is True
    web.post("/api/admin/leistungstage/2/close", status=409)
    web.post("/api/locations/3/vote", status=409)

    assert not pubs.db.getLeistungstag(2).closed


# --- twice the same ------------------------------------------------------


def test_a_lost_answer_does_not_count_twice(web, pubs):
    """Somebody in a bad network presses again, and nothing is sent twice"""
    web.press = "a"
    first = web.post("/api/admin/message", text="Servus")
    again = web.post("/api/admin/message", text="Servus")
    web.press = "b"
    web.post("/api/admin/message", text="Servus")

    assert again == first
    assert log(pubs).count("message") == 2


def test_what_broke_may_be_tried_again(web, pubs, monkeypatch):
    web.press = "a"
    real = pubs.helper.db.getLeistungstag
    broken = MagicMock(side_effect=RuntimeError("weg"))
    monkeypatch.setattr(pubs.db, "getLeistungstag", broken)
    web.post("/api/admin/leistungstage/2/close", status=500)
    monkeypatch.setattr(pubs.db, "getLeistungstag", real)

    web.post("/api/admin/leistungstage/2/close")

    assert pubs.db.getLeistungstag(2).closed


def test_it_still_runs(web, pubs, monkeypatch):
    """The first is not through yet, so nobody knows its answer"""
    web.press = "a"
    answers = []
    monkeypatch.setattr(
        "leistungsbot.web.admin.actions.send_message",
        lambda *_: answers.append(
            web.ask("POST", "/api/admin/message", text="Servus").status_code,
        ),
    )

    web.post("/api/admin/message", text="Servus")

    assert answers == [503]


def test_an_answer_is_only_kept_for_trying_again():
    """Later the same button means something new"""
    now = [0.0]
    presses = Presses(clock=lambda: now[0])
    answer = Response("done")

    assert presses.begin(ME, "a") is None
    presses.end(ME, "a", answer)
    now[0] = KEPT - 1
    assert presses.begin(ME, "a") is answer
    now[0] = KEPT + 1
    assert presses.begin(ME, "a") is None


def test_nobody_pushes_out_the_answer_of_somebody_else():
    presses = Presses()
    answer = Response("done")
    presses.begin(ME, "a")
    presses.end(ME, "a", answer)

    for number in range(PRESSES + 1):
        presses.begin(43, str(number))
        presses.end(43, str(number), Response("no", status=403))

    assert presses.begin(ME, "a") is answer
    assert len(presses.answers[43]) == PRESSES


def test_what_still_runs_is_not_forgotten():
    presses = Presses()
    for number in range(PRESSES):
        presses.begin(ME, str(number))

    with pytest.raises(Refused):
        presses.begin(ME, "one too many")
    with pytest.raises(Refused):
        presses.begin(ME, "0")


def test_the_press_of_somebody_else_is_another(web, pubs):
    web.press = "a"
    web.post("/api/admin/message", text="Servus")
    web.proof = "tma " + init_data(
        when=datetime.now(),
        user={"id": 43, "first_name": "Berta"},
    )
    web.post("/api/admin/message", text="Servus")

    assert log(pubs).count("message") == 2


# --- the pages ----------------------------------------------------------


def test_the_page_can_be_framed_by_telegram_only(web):
    answer = web.client.get("/")

    assert answer.status_code == 200
    policy = answer.headers["Content-Security-Policy"]
    assert "frame-ancestors https://web.telegram.org" in policy
    assert "'unsafe" not in policy


def test_the_answers_are_nobody_elses(web):
    headers = web.ask("GET", "/api/me").headers

    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]


def test_what_is_coming_up(web):
    (shown,) = web.get("/api/next")

    assert shown["title"].startswith("Leistungstag 2: Bar B")
    assert shown["date"] == TUESDAY.isoformat()
    assert shown["location"]["url"] == "https://maps.example/a"
    assert shown["coming"] == ["Alma"]


def test_the_history_is_what_has_been(web):
    assert [visit["name"] for visit in web.get("/api/history")] == ["Bar A"]


def test_rating_what_was(web, pubs):
    assert web.get("/api/leistungstage/1")["may_rate"] is True

    ratings = {"🍺 Bier": 5, "🍽 Essen": 2}
    web.post("/api/leistungstage/1/rating", ratings=ratings)

    shown = web.get("/api/leistungstage/1")
    assert shown["may_rate"] is False
    assert shown["rating"] == 3.5
    assert shown["criteria"] == [
        {"name": "🍺 Bier", "rating": 5},
        {"name": "🍽 Essen", "rating": 2},
    ]
    web.post("/api/leistungstage/1/rating", status=409, ratings=ratings)


@pytest.mark.parametrize(
    "ratings",
    [{}, {"🍺 Bier": 6}, {"🍺 Bier": 0}, {"🍺 Bier": True}, {"Wein": 3}, []],
)
def test_a_rating_that_is_none(web, pubs, ratings):
    web.post("/api/leistungstage/1/rating", status=400, ratings=ratings)

    assert not pubs.db.hasRated(1, ME)


def test_nobody_rates_the_future(web):
    web.post(
        "/api/leistungstage/2/rating",
        status=400,
        ratings={"🍺 Bier": 3},
    )


def test_wanting_to_go_somewhere(web, pubs):
    (wish,) = web.get("/api/locations")
    assert (wish["name"], wish["votes"], wish["mine"]) == ("Bar C", 0, False)

    assert web.post("/api/locations/3/vote") == {"mine": True, "votes": 1}

    (wish,) = web.get("/api/locations")
    assert (wish["votes"], wish["mine"]) == (1, True)
    assert web.post("/api/locations/3/vote") == {"mine": False, "votes": 0}
    web.post("/api/locations/99/vote", status=404)


def test_adding_a_location(web, pubs):
    found = web.get("/api/places?q=bar")
    assert found[0] == {
        "place_id": "place-a",
        "name": "Bar A",
        "address": "Adresse A",
    }
    pubs.helper.google.getPlaceInfo.return_value = {"name": "Bar D"}

    web.post("/api/locations", place_id="place-d", name="Hihi")

    added = pubs.db.getLocationInfo("Bar D")
    assert (added.place_id, added.added_by) == ("place-d", ME)
    web.post("/api/locations", status=409, place_id="place-d")


def test_adding_what_google_does_not_know(web, pubs):
    pubs.helper.google.getPlaceInfo.return_value = {}

    web.post("/api/locations", status=400, place_id="nix")
    web.get("/api/places?q=", status=400)

    assert len(pubs.db.getLocations()) == 3


def test_the_statistics(web):
    shown = web.get(f"/api/statistik?year={(TODAY - timedelta(1)).year}")

    assert shown["total"] == 1
    assert shown["by_type"] == {"normal": 1}
    assert shown["regulars"] == [["Alma", 1]]
    web.get("/api/statistik?year=5", status=400)


def test_a_photo_comes_through_the_bot(web, pubs):
    file = MagicMock(file_id="f", file_unique_id="u")
    pubs.db.addPhoto(1, "gruppe", file, False, ME, datetime.now())
    pubs.bot.get_file = MagicMock()
    pubs.bot.download_file = MagicMock(return_value=b"\xff\xd8\xffrest")
    assert web.get("/api/leistungstage/1")["photos"] == [
        {"key": 1, "kind": "gruppe"},
    ]

    answer = web.ask("GET", "/api/photos/1")
    assert answer.mimetype == "image/jpeg"
    assert answer.data == b"\xff\xd8\xffrest"

    pubs.bot.download_file.return_value = b"<script>"
    web.get("/api/photos/1", status=415)
    web.get("/api/photos/2", status=404)


def test_something_that_breaks_is_reported(web, pubs, monkeypatch):
    monkeypatch.setattr(
        pubs.db,
        "getWishlist",
        MagicMock(side_effect=RuntimeError("/data/secret")),
    )

    answer = web.get("/api/locations", status=500)

    assert "secret" not in str(answer)
    support.assert_said(pubs, "GET /api/locations")


def test_the_devs_hear_of_the_same_error_once(web, pubs, monkeypatch):
    """Everybody can open the app, and nobody should flood the dev chat"""
    monkeypatch.setattr(
        pubs.db,
        "getWishlist",
        MagicMock(side_effect=RuntimeError("weg")),
    )

    for _ in range(3):
        web.get("/api/locations", status=500)

    assert len(support.sent_texts(pubs)) == 1


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/leistungstage/99999999999999999999"),
        ("DELETE", "/api/admin/locations/99999999999999999999"),
    ],
)
def test_a_number_the_database_cannot_hold(web, pubs, method, path):
    assert web.ask(method, path).status_code == 404
    assert support.sent_texts(pubs) == []


def test_nothing_there_is_not_an_error_for_the_devs(web, pubs):
    web.get("/api/nix", status=404)
    web.get("/api/leistungstage/99", status=404)

    assert support.sent_texts(pubs) == []


# --- the admins ---------------------------------------------------------


def test_publishing_a_leistungstag(web, pubs):
    when = (TUESDAY + timedelta(days=7)).isoformat()

    web.post("/api/admin/leistungstage", type=2, location=3, date=when)

    published = pubs.db.getLatest()
    assert published.type == LeistungsTyp.KONKURENZ
    assert published.location == 3
    assert published.date.isoformat() == when
    assert pubs.bot.send_poll.call_args.args[0] == support.LEISTUNGSCHAT_ID
    assert log(pubs) == ["konkurrenzpoll"]
    # pressed twice
    web.post(
        "/api/admin/leistungstage",
        status=409,
        type=2,
        location=3,
        date=when,
    )
    assert pubs.bot.send_poll.call_count == 1


@pytest.mark.parametrize(
    "wrong",
    [
        {"type": 4},
        {"type": "1"},
        {"location": 99},
        {"date": "morgen"},
        {"date": "2020-01-07"},
        {"date": None},
    ],
)
def test_publishing_nonsense(web, pubs, wrong):
    request = {"type": 1, "location": 3, "date": TUESDAY.isoformat(), **wrong}

    answer = web.ask("POST", "/api/admin/leistungstage", **request)

    assert answer.status_code in (400, 404)
    pubs.bot.send_poll.assert_not_called()


def check(web, **values):
    query = {"location": 3, "type": 1, "date": TUESDAY.isoformat(), **values}
    return web.get(
        "/api/admin/check?" + "&".join(f"{k}={v}" for k, v in query.items()),
    )


def test_a_tuesday_in_an_open_pub_is_fine(web):
    assert check(web) == {"warnings": [], "hours": "Dienstag: 17:00–02:00"}


def test_what_speaks_against_it(web, pubs):
    google = pubs.helper.google
    google.getBusinessStatus.return_value = "CLOSED_TEMPORARILY"
    google.checkOpenHours.return_value = (Openness.CLOSED, "")

    wednesday = (TUESDAY + timedelta(days=1)).isoformat()
    warnings = check(web, location=1, date=wednesday)["warnings"]

    assert len(warnings) == 4
    assert "Blasphemie" in warnings[0]


def test_google_does_not_have_to_answer(web, pubs):
    pubs.helper.google.getBusinessStatus.side_effect = RuntimeError("quota")

    assert check(web)["warnings"] == ["I was ned, ob de offn hom."]


def test_closing_a_poll(web, pubs):
    web.post("/api/admin/leistungstage/2/close")

    assert pubs.db.getLeistungstag(2).closed
    support.assert_said(pubs, "Schluss, aus, vorbei")
    assert log(pubs) == ["closepoll"]
    web.post("/api/admin/leistungstage/2/close", status=409)
    assert log(pubs) == ["closepoll"]


def test_closing_it_quietly(web, pubs):
    web.post("/api/admin/leistungstage/2/close", sneaky=True)

    assert pubs.db.getLeistungstag(2).closed
    assert support.sent_texts(pubs) == []
    assert log(pubs) == ["sneaky_closepoll"]


def test_reminding(web, pubs):
    web.post("/api/admin/leistungstage/2/remind", status=409)
    pubs.db.rememberMember(44, "Carla")

    web.post("/api/admin/leistungstage/2/remind")

    support.assert_said(pubs, "Letzte Chance")
    assert log(pubs) == ["sendreminder"]


def test_going_somewhere_else(web, pubs):
    web.post("/api/admin/leistungstage/2/location", location=3)

    assert pubs.db.getLeistungstag(2).location == 3
    assert log(pubs) == ["switcheroo"]
    web.post("/api/admin/leistungstage/2/location", status=409, location=3)
    web.post("/api/admin/leistungstage/2/location", status=404, location=9)


def test_purging(web, pubs):
    web.delete("/api/admin/leistungstage/2")

    assert pubs.db.getLeistungstag(2) is None
    assert log(pubs) == ["purge"]
    web.delete("/api/admin/leistungstage/2", status=404)


def test_who_was_there(web, pubs):
    people = web.get("/api/admin/leistungstage/1/attendance")
    assert [(p["name"], p["came"]) for p in people] == [
        ("Alma", True),
        ("Berta", False),
    ]
    berta = people[1]["key"]

    web.post("/api/admin/leistungstage/1/attendance", came=[berta])

    people = web.get("/api/admin/leistungstage/1/attendance")
    assert [p["came"] for p in people] == [False, True]
    (entry,) = pubs.db.getAdminLog(10)
    assert entry["details"]["no_show"] == ["Alma"]
    assert entry["details"]["unannounced"] == ["Berta"]
    web.post("/api/admin/leistungstage/1/attendance", status=400, came=[99])


def test_removing_a_location(web, pubs):
    web.delete("/api/admin/locations/3")
    web.delete("/api/admin/locations/1", status=409)

    names = [place["name"] for place in web.get("/api/admin/locations")]
    assert names == ["Bar A", "Bar B"]
    assert log(pubs) == ["remove_location"]


def test_a_message_for_everybody(web, pubs):
    web.post("/api/admin/message", text="Servus\n  eich", leistungstag=2)

    sent = pubs.bot.send_message.call_args
    assert sent.args == (support.LEISTUNGSCHAT_ID, "Servus\neich")
    assert sent.kwargs == {"reply_to_message_id": 555}
    assert log(pubs) == ["message"]
    web.post("/api/admin/message", status=400, text="  ")
    web.post("/api/admin/message", status=400, text="x" * 4097)


def test_the_backup_goes_to_whoever_wants_it(web, pubs):
    web.post("/api/admin/backup")

    ((chat_id, name, _),) = support.sent_documents(pubs)
    assert chat_id == ME
    assert log(pubs) == ["backup"]


def test_the_admin_log(web, pubs):
    web.post("/api/admin/leistungstage/2/close")

    (line,) = web.get("/api/admin/log")
    assert "Alma Ä: closepoll (location: Bar B)" in line


def test_the_fees(web, pubs, monkeypatch):
    assert web.get("/api/admin/fees") == {"fee": None}
    monkeypatch.setitem(lc.config, "membership_fee", "20")
    year = TODAY.year

    paid = web.post("/api/admin/fees", member=1, year=year, amount="5")
    web.post("/api/admin/fees", member=1, year=year)
    web.post("/api/admin/fees", status=409, member=1, year=year)

    shown = web.get("/api/admin/fees")
    assert shown["total"] == "20,00 €"
    assert [m["missing"] for m in shown["members"]] == [None, "20,00 €"]
    web.delete(f"/api/admin/fees/{paid['payment']}")
    web.delete(f"/api/admin/fees/{paid['payment']}", status=404)
    shown = web.get("/api/admin/fees")
    assert shown["members"][0]["missing"] == "5,00 €"
    assert log(pubs) == ["bezahlt"] * 3
    web.post("/api/admin/fees", status=400, member=1, year=year, amount="vü")
    web.post("/api/admin/fees", status=400, member=99, year=year)
    web.post("/api/admin/fees", status=400, member=1, year=99)
