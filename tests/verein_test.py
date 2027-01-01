# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Members (#62), the Vorstand (#55) and the admin log (#128)."""

from __future__ import annotations

import pytest

from leistungsbot import Commands
from leistungsbot import adminlog
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.verein import Role
from tests import support

ALMA, BERTL = 1, 2


@pytest.fixture
def members(live):
    live.db.rememberMember(ALMA, "Alma")
    live.db.rememberMember(BERTL, "Bertl")
    return live


def actions(app) -> list[str]:
    return [entry["action"] for entry in app.db.getAdminLog(20)]


# --- members ------------------------------------------------------------


def test_the_members_are_listed(members):
    members.db.setMemberLeft(2, True)

    support.send_command(members, "/mitglieder")

    support.assert_said(members, "Mitglieder (1)\nAlma, dabei seit ")
    support.assert_said(members, "Ausgetreten (1)\nBertl, ")


def test_an_empty_list_has_no_keyboard(live):
    support.send_command(live, "/mitglieder")

    support.assert_no_dev_error(live)
    assert support.last_markup_or_none(live) is None


def test_a_button_lets_a_member_leave_and_return(members):
    support.press(members, {"🍻member": 2})
    assert [m["name"] for m in members.db.getMembers()] == ["Alma"]

    support.press(members, {"🍻member": 2})
    assert len(members.db.getMembers()) == 2
    assert actions(members) == ["mitglieder", "mitglieder"]
    support.assert_no_dev_error(members)


def test_replying_to_somebody_makes_them_a_member(live):
    support.send_command(
        live,
        "/mitglied",
        reply_to_message=support.message_payload("servas", user_id=77),
    )

    support.assert_no_dev_error(live)
    assert [m["user_id"] for m in live.db.getMembers()] == [77]


def test_a_new_member_needs_a_message_to_reply_to(live):
    support.send_command(live, "/mitglied")

    support.assert_said(live, "Antwort")
    assert live.db.getMembers() == []


@pytest.mark.parametrize(
    "command",
    ["/mitglieder", "/mitglied", "/set_vorstand", "/adminlog"],
)
def test_not_for_everybody(live, command):
    live.plebs.add(support.ADMIN_USER_ID)

    support.send_command(live, command)

    support.assert_said(live, "nicht für den Pöbel")


# --- the Vorstand -------------------------------------------------------


def test_an_empty_vorstand(live):
    support.send_command(live, "/vorstand")

    support.assert_said(live, "Obmann/Obfrau: nu neamd")


def test_setting_and_replacing_a_role(members):
    support.send_command(members, "/set_vorstand")
    support.press(members, {"🍻role": int(Role.OBMANN)})
    support.press(members, {"🍻role_to": [int(Role.OBMANN), ALMA]})
    support.press(members, {"🍻role_to": [int(Role.OBMANN), BERTL]})

    assert members.db.getRoles() == {Role.OBMANN: ["Bertl"]}
    support.assert_no_dev_error(members)

    support.send_command(members, "/vorstand")
    support.assert_said(members, "Obmann/Obfrau: Bertl")
    assert actions(members)[0] == "set_vorstand"


def test_there_are_several_rechnungspruefer(members):
    role = Role.RECHNUNGSPRUEFER
    members.db.toggleRole(role, ALMA)
    members.db.toggleRole(role, BERTL)
    assert members.db.getRoles() == {role: ["Alma", "Bertl"]}

    members.db.toggleRole(role, ALMA)
    assert members.db.getRoles() == {role: ["Bertl"]}


# --- the admin log ------------------------------------------------------


def test_every_admin_command_is_accounted_for():
    admin = {
        c.command for c in Commands.ALL if c.access is Commands.Access.ADMIN
    }
    assert adminlog.LOGGED | adminlog.READ_ONLY == admin
    assert not adminlog.LOGGED & adminlog.READ_ONLY


def test_publishing_and_purging_are_logged(live):
    live.db.addLocation("place-a", "Bar A")
    rand_id = live.helper.send_leistungstag(
        support.GROUP_CHAT_ID,
        "Bar A",
        LeistungsTyp.KONKURENZ,
    )

    support.press(live, {"🍻publish": rand_id})
    support.press(live, {"🍻purge": 1})

    entries = live.db.getAdminLog(20)
    assert [e["action"] for e in entries] == ["purge", "konkurrenzpoll"]
    assert entries[0]["leistungstag"] == 1
    assert entries[0]["details"]["location"] == "Bar A"
    assert entries[0]["user_id"] == support.ADMIN_USER_ID


def test_the_other_actions_are_logged(live):
    live.db.addLocation("place-a", "Bar A")
    live.db.addLocation("place-b", "Bar B")
    rand_id = live.helper.send_leistungstag(support.GROUP_CHAT_ID, "Bar A")
    support.press(live, {"🍻publish": rand_id})

    support.send_command(live, "/sendreminder")
    support.press(live, {"🍻open": 1})
    support.send_command(live, "/closepoll")
    support.press(live, {"🍻open": 1})
    support.send_command(live, "/switcheroo")
    support.send_command(live, "1")
    support.send_command(live, "Bar B")
    support.send_command(live, "/remove_location")
    support.send_command(live, "Bar A")
    support.send_command(live, "/backup")
    support.press(
        live,
        {"🍻no": None},
        reply_to_message=support.message_payload("/message hallo"),
    )

    support.assert_no_dev_error(live)
    assert actions(live)[::-1] == [
        "leistungspoll",
        "sendreminder",
        "closepoll",
        "switcheroo",
        "remove_location",
        "backup",
        "message",
    ]


def test_a_failed_action_is_not_logged(live):
    support.press(live, {"🍻purge": 999})

    assert live.db.getAdminLog(20) == []


def test_a_broken_log_does_not_break_the_action(live, monkeypatch):
    def broken(*args):
        raise RuntimeError("disk full")

    monkeypatch.setattr(live.db, "logAction", broken)

    support.send_command(live, "/backup")

    support.assert_no_dev_error(live)


def test_the_log_is_listed(live):
    live.helper.log_action(None, "closepoll", 3, location="Bar A")
    live.helper.log_action(None, "backup")

    support.send_command(live, "/adminlog 1")

    support.assert_said(live, "Scheduler: backup")
    support.assert_not_said(live, "Bar A")


@pytest.mark.parametrize("argument", ["alles", "0", "-3", "1 2"])
def test_a_wrong_number_is_explained(live, argument):
    support.send_command(live, f"/adminlog {argument}")

    support.assert_said(live, "/adminlog 20")


def test_whoever_leaves_gives_up_their_role(members):
    members.db.toggleRole(Role.RECHNUNGSPRUEFER, ALMA)

    members.db.setMemberLeft(ALMA, True)
    members.db.setMemberLeft(ALMA, False)

    assert members.db.getRoles() == {}


def test_namesakes_are_told_apart(members):
    members.db.rememberMember(BERTL, "Alma")
    members.db.toggleRole(Role.OBMANN, ALMA)

    support.press(members, {"🍻role": int(Role.OBMANN)})

    labels = support.button_labels(support.last_markup(members))
    assert sorted(labels) == ["Alma", "❌ Alma"]


def test_an_old_button_gives_no_role_to_whoever_left(members):
    members.db.setMemberLeft(ALMA, True)

    support.press(members, {"🍻role_to": [int(Role.OBMANN), ALMA]})

    support.assert_said(members, "nimma dabei")
    assert members.db.getRoles() == {}
