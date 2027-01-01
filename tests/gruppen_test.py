# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The chats the bot is added to, and who counts as an owner."""

from __future__ import annotations

from types import SimpleNamespace

import confuse
import pytest
from telebot.apihelper import ApiTelegramException

from leistungsbot import leistungs_config as lc
from leistungsbot import owners
from tests import support

OWNER = 42
GROUP = -5001


@pytest.fixture
def owned(live, monkeypatch):
    monkeypatch.setitem(lc.config, "owner_ids", (OWNER,))
    return live


def member(status, **extra):
    return SimpleNamespace(status=status, **extra)


def add(app, chat_id=GROUP, by=43, old="left", new="member", **chat):
    """Somebody adds the bot to a chat, as telegram tells it"""
    app.bot.process_new_my_chat_member(
        [
            SimpleNamespace(
                chat=SimpleNamespace(
                    **{
                        "id": chat_id,
                        "type": "group",
                        "title": "Kegelrunde",
                        "username": None,
                        **chat,
                    },
                ),
                from_user=SimpleNamespace(
                    id=by,
                    username="berta",
                    full_name="Berta",
                ),
                old_chat_member=member(old),
                new_chat_member=(
                    new if not isinstance(new, str) else member(new)
                ),
            ),
        ],
    )


def left(app):
    return [args[0] for name, args, _ in app.outbox if name == "leave_chat"]


def test_it_does_not_stay_just_anywhere(owned):
    add(owned)

    assert left(owned) == [GROUP]
    assert owned.bot.send_message.call_args.args[0] == OWNER
    support.assert_said(owned, "Kegelrunde")
    entry = owned.db.getAdminLog(1)[0]
    assert (entry["action"], entry["details"]["chat"]) == (
        "gruppe",
        "Kegelrunde",
    )
    assert owned.db.getChats()[0]["present"] == 0


@pytest.mark.parametrize(
    "chat_id",
    [support.LEISTUNGSCHAT_ID, support.LEISTUNGSADMIN_ID, support.DEV_CHAT_ID],
)
def test_it_stays_where_it_belongs(owned, chat_id):
    add(owned, chat_id)

    assert left(owned) == []


def test_a_configured_name_is_as_good_as_an_id(owned, monkeypatch):
    monkeypatch.setitem(lc.config, "backupchat_id", "@LeistungsBackup")

    add(owned, type="channel", username="leistungsbackup", new="administrator")

    assert left(owned) == []
    # and there is nothing to decide about it, so nobody can block it
    assert owned.db.getChats() == []


def test_an_owner_takes_it_along(owned):
    add(owned, by=OWNER)

    assert left(owned) == []
    assert owned.db.getChatAllowed(GROUP) is True
    # and from then on anybody can add it there again
    add(owned)
    assert left(owned) == []


def test_it_only_acts_on_being_added(owned):
    """It may have been in there since before there were any rules"""
    add(owned, old="member", new="administrator")
    add(owned, old="member", new="left")
    add(owned, type="private")

    assert left(owned) == []
    assert owned.db.getChats()[0]["present"] == 0


def test_in_a_blacklist_everything_else_is_fine(owned, monkeypatch):
    monkeypatch.setitem(lc.config, "group_mode", "blacklist")
    add(owned)
    assert left(owned) == []

    owned.db.setChatAllowed(GROUP, False)
    add(owned)
    assert left(owned) == [GROUP]


def test_restricted_is_in_there_as_well(owned):
    add(owned, new=member("restricted", is_member=True))

    assert left(owned) == [GROUP]


def test_a_group_that_was_upgraded_is_still_ours(owned):
    new_id = -1001234567890
    owned.bot.send_chat_action.side_effect = ApiTelegramException(
        "sendChatAction",
        None,
        {
            "error_code": 400,
            "description": "group chat was upgraded to a supergroup chat",
            "parameters": {"migrate_to_chat_id": new_id},
        },
    )

    add(owned, new_id)

    assert left(owned) == []


def test_so_is_one_nobody_has_decided_about(owned):
    """It was there before the rules, and only its id is another one"""
    add(owned, old="member", new="administrator")

    def typing(chat_id, _):
        if chat_id == GROUP:
            raise ApiTelegramException(
                "sendChatAction",
                None,
                {
                    "error_code": 400,
                    "description": "group chat was upgraded",
                    "parameters": {"migrate_to_chat_id": -1001234567890},
                },
            )

    owned.bot.send_chat_action.side_effect = typing

    add(owned, -1001234567890)

    assert left(owned) == []


def test_the_devs_hear_of_it_if_no_owner_can(owned):
    owned.bot.send_message.side_effect = lambda chat_id, *_, **__: (
        (_ for _ in ()).throw(RuntimeError("blocked"))
        if chat_id == OWNER
        else None
    )

    add(owned)

    assert owned.bot.send_message.call_args.args[0] == support.DEV_CHAT_ID


def test_a_chat_it_cannot_leave_is_reported(owned):
    owned.bot.leave_chat.side_effect = RuntimeError("no way")

    add(owned)

    support.assert_said(owned, "no way")


# --- owners -------------------------------------------------------------


def user(id, username):
    return SimpleNamespace(id=id, username=username)


def test_with_ids_a_name_is_worth_nothing(monkeypatch, caplog):
    monkeypatch.setitem(lc.config, "owner_ids", (OWNER,))

    assert owners.is_owner(user(OWNER, "somebody"))
    assert not owners.is_owner(user(43, "eckphi"))
    owners.warn_about_names()
    assert caplog.text == ""


def test_without_ids_it_is_the_name_for_now(caplog):
    assert owners.is_owner(user(43, "eckphi"))
    assert not owners.is_owner(user(OWNER, None))
    owners.warn_about_names()
    assert "owner_ids" in caplog.text


@pytest.mark.parametrize(
    ("written", "read"),
    [(42, (42,)), ([42, "43"], (42, 43)), ("42, 43", (42, 43)), (None, None)],
)
def test_the_ids_in_the_configuration(written, read):
    config = confuse.Configuration("test", read=False)
    config.set({"owner_ids": written})

    assert config["owner_ids"].get(lc.template["owner_ids"]) == read


def test_a_name_among_the_ids_is_said_so():
    config = confuse.Configuration("test", read=False)
    config.set({"owner_ids": ["eckphi"]})

    with pytest.raises(confuse.ConfigError, match="telegram user id"):
        config["owner_ids"].get(lc.template["owner_ids"])


# --- who may do what ----------------------------------------------------


def test_an_owner_makes_somebody_an_admin(owned):
    owned.plebs.add(43)
    assert not owned.helper.user_has_permission(43)

    owned.db.setAccess(43, True)
    assert owned.helper.user_has_permission(43)

    owned.db.setAccess(43, None)
    assert not owned.helper.user_has_permission(43)


def test_an_owner_takes_it_away(owned):
    owned.db.setAccess(43, False)

    support.send_command(owned, "/adminlog", user_id=43)

    support.assert_said(owned, "Pöbel")


def test_the_menus_follow_what_was_decided(owned):
    owned.db.setAccess(43, True)
    owned.db.setAccess(44, False)
    owned.bot.get_chat_administrators.return_value = [
        SimpleNamespace(user=SimpleNamespace(id=44, is_bot=False)),
    ]

    owned.publish_commands()

    def chats(name):
        return [
            getattr(kwargs.get("scope"), "chat_id", None)
            for method, _, kwargs in owned.outbox
            if method == name
        ]

    assert 43 in chats("set_my_commands")
    assert 44 not in chats("set_my_commands")
    assert 44 in chats("delete_my_commands")


def test_the_menu_goes_with_the_rights(owned):
    """Telegram does not even know them in the leistungschat"""
    owned.bot.get_chat_member.side_effect = ApiTelegramException(
        "getChatMember",
        None,
        {"error_code": 400, "description": "Bad Request: user not found"},
    )

    owned.update_menu(43)

    assert owned.outbox[-1][0] == "delete_my_commands"


def test_when_somebody_was_last_seen(owned):
    owned.db.rememberMember(43, "Berta", seen=False)
    assert owned.db.getUserOverview()[0]["last_seen"] is None

    support.send_command(owned, "/version", user_id=43)

    assert owned.db.getUserOverview()[0]["last_seen"]
