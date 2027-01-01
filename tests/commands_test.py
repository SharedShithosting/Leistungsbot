# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The command registry, /help, and the menu telegram is told about.

The interesting test here is `test_every_registered_command_is_in_the
_registry`: it reads the commands back off the live TeleBot instance, so a
handler that stops going through `Commands` fails the suite instead of
quietly dropping out of /help.
"""

from __future__ import annotations

import json
import re

import pytest
import telebot

from leistungsbot import Commands
from leistungsbot import leistungs_config as lc
from tests import support


def registered_commands(app) -> set[str]:
    """Every command name telebot will actually dispatch on."""
    found: set[str] = set()
    for handler in app.bot.message_handlers:
        found.update(handler["filters"].get("commands") or [])
    return found


def registry_commands() -> set[str]:
    return {name for c in Commands.ALL for name in c.names}


def test_every_registered_command_is_in_the_registry(app):
    assert registered_commands(app) - registry_commands() == set()


def test_every_registry_command_has_a_handler(app):
    assert registry_commands() - registered_commands(app) == set()


def test_command_names_are_unique():
    names = [name for c in Commands.ALL for name in c.names]
    assert len(names) == len(set(names))


def test_no_command_carries_a_leading_slash():
    # /help builds them, telegram rejects them with one
    assert all(not c.command.startswith("/") for c in Commands.ALL)


def test_aliases_reach_the_same_handler(app):
    handlers = [
        h["function"]
        for h in app.bot.message_handlers
        if "stats" in (h["filters"].get("commands") or [])
    ]
    assert len(handlers) == 1
    assert (
        "groups"
        in [
            h["filters"]["commands"]
            for h in app.bot.message_handlers
            if h["function"] is handlers[0]
        ][0]
    )


# --- what each audience is told ----------------------------------------


def test_public_sees_only_public_commands():
    visible = Commands.visible_to(Commands.Access.PUBLIC)
    assert all(c.access is Commands.Access.PUBLIC for c in visible)
    assert Commands.PURGE not in visible
    assert Commands.HELP in visible


def test_admin_sees_the_admin_commands_too():
    visible = Commands.visible_to(Commands.Access.ADMIN)
    assert Commands.PURGE in visible
    assert Commands.HELP in visible
    assert Commands.BOTLOGS not in visible


def test_owner_sees_everything():
    assert Commands.visible_to(Commands.Access.OWNER) == list(Commands.ALL)


# --- /help --------------------------------------------------------------


def test_help_lists_the_commands(app):
    support.send(app, support.make_message("/help"))
    said = "\n".join(support.sent_texts(app))
    assert "/leistungspoll - Create a new poll for next week" in said
    support.assert_no_dev_error(app)


def test_help_keeps_the_joke(app):
    support.send(app, support.make_message("/help"))
    support.assert_said(app, "Eiso i hüf da do ned")


# The sender is an owner by username *and* an admin of the leistungschat by
# default, so the audience tests have to say who is asking. `pleb` demotes
# the chat membership, `username=` steps out of the `usernames` config.
STRANGER = "hackl"


def test_help_hides_admin_commands_from_a_pleb(pleb):
    support.send(pleb, support.make_message("/help", username=STRANGER))
    support.assert_not_said(pleb, "/purge")
    support.assert_not_said(pleb, "/botlogs")
    support.assert_said(pleb, "/alive")


def test_help_shows_admin_commands_to_an_admin(app):
    support.send(app, support.make_message("/help", username=STRANGER))
    support.assert_said(app, "/purge")
    support.assert_not_said(app, "/botlogs")


def test_help_shows_everything_to_an_owner(app):
    support.send(app, support.make_message("/help"))
    support.assert_said(app, "/botlogs")


def test_a_stranger_stays_public_when_telegram_cannot_be_asked(app):
    app.bot.get_chat_member.side_effect = RuntimeError("no such chat")
    message = support.make_message("/help", username=STRANGER)
    assert app.access_of(message) is Commands.Access.PUBLIC


# --- the menu telegram gets --------------------------------------------


def menus(app) -> dict[tuple[str, str | None], list[str]]:
    """The published command names, per ``(scope type, chat id)``.

    Read off what the scope serialises to, which is what telegram gets.
    """
    found = {}
    for call in app.bot.set_my_commands.call_args_list:
        scope = call.kwargs.get("scope")
        raw = json.loads(scope.to_json()) if scope else {"type": "default"}
        key = (raw["type"], str(raw["chat_id"]) if "chat_id" in raw else None)
        found[key] = [c.command for c in call.args[0]]
    return found


def names_for(access: Commands.Access) -> list[str]:
    return [c.command for c in Commands.visible_to(access)]


def chat_admin(user_id: int, username: str, is_bot: bool = False):
    return telebot.types.ChatMemberAdministrator(
        user=telebot.types.User(
            id=user_id,
            is_bot=is_bot,
            first_name="Test",
            username=username,
        ),
        status="administrator",
        can_be_edited=False,
        is_anonymous=False,
        can_manage_chat=True,
        can_delete_messages=True,
        can_manage_video_chats=True,
        can_restrict_members=True,
        can_promote_members=False,
        can_change_info=True,
        can_invite_users=True,
        can_post_stories=False,
        can_edit_stories=False,
        can_delete_stories=False,
    )


DEFAULT = ("default", None)
LEISTUNGSCHAT_ADMINS = ("chat_administrators", str(support.LEISTUNGSCHAT_ID))
ADMIN_GROUP = ("chat", str(support.LEISTUNGSADMIN_ID))


def test_every_command_name_is_one_telegram_accepts():
    # one bad name and telegram rejects the whole list it is in
    for command in Commands.ALL:
        assert re.fullmatch(r"[a-z0-9_]{1,32}", command.command)


def test_everybody_gets_only_the_public_commands(app):
    app.publish_commands()
    assert menus(app)[DEFAULT] == names_for(Commands.Access.PUBLIC)


def test_admins_of_the_leistungschat_get_the_admin_commands_there(app):
    app.publish_commands()
    assert menus(app)[LEISTUNGSCHAT_ADMINS] == names_for(Commands.Access.ADMIN)


def test_the_admin_group_gets_the_admin_commands(app):
    app.publish_commands()
    assert menus(app)[ADMIN_GROUP] == names_for(Commands.Access.ADMIN)


def test_an_admin_group_that_is_the_leistungschat_stays_public(
    app,
    monkeypatch,
):
    """A chat wide menu there would show the admin commands to everybody."""
    monkeypatch.setitem(
        lc.config,
        "leistungsadmin_id",
        str(support.LEISTUNGSCHAT_ID),
    )
    app.publish_commands()
    assert [key for key in menus(app) if key[0] == "chat"] == []
    assert LEISTUNGSCHAT_ADMINS in menus(app)


def test_an_admin_gets_the_admin_commands_in_private(app):
    app.bot.get_chat_administrators.return_value = [chat_admin(77, STRANGER)]
    app.publish_commands()
    app.bot.get_chat_administrators.assert_called_once_with(
        lc.config["leistungschat_id"],
    )
    assert menus(app)[("chat", "77")] == names_for(Commands.Access.ADMIN)


def test_an_owner_gets_everything_in_private(app):
    app.bot.get_chat_administrators.return_value = [
        chat_admin(42, support.ADMIN_USERNAME),
    ]
    app.publish_commands()
    assert menus(app)[("chat", "42")] == names_for(Commands.Access.OWNER)


def test_bots_among_the_admins_get_no_menu(app):
    app.bot.get_chat_administrators.return_value = [
        chat_admin(support.BOT_USER_ID, support.BOT_USERNAME, is_bot=True),
    ]
    app.publish_commands()
    assert ("chat", str(support.BOT_USER_ID)) not in menus(app)


def test_one_unreachable_admin_does_not_cost_the_others_their_menu(app):
    """Telegram has no private chat with somebody who never wrote the bot."""
    app.bot.get_chat_administrators.return_value = [
        chat_admin(77, "never_started"),
        chat_admin(78, STRANGER),
    ]
    reached = []

    def publish(commands, scope=None):
        if scope is not None and scope.chat_id == 77:
            raise RuntimeError("chat not found")
        reached.append(scope.chat_id if scope else None)

    app.bot.set_my_commands.side_effect = publish
    app.publish_commands()
    assert 78 in reached


def test_publish_commands_survives_a_failing_api(app):
    app.bot.set_my_commands.side_effect = RuntimeError("telegram said no")
    app.bot.get_chat_administrators.side_effect = RuntimeError("nor this")
    app.publish_commands()  # must not raise


# --- keeping a private menu current ------------------------------------
#
# The startup pass cannot reach an admin who has not opened a chat with the
# bot yet, and does not hear about anybody promoted or demoted later.


@pytest.mark.parametrize("command", ["/start", "/help"])
def test_writing_the_bot_in_private_brings_the_admin_menu(app, command):
    support.send_command(
        app,
        command,
        user_id=77,
        chat_id=77,
        chat_type="private",
        username=STRANGER,
    )
    assert menus(app) == {
        ("chat", "77"): names_for(Commands.Access.ADMIN),
    }


def test_a_demoted_admin_loses_the_private_menu(pleb):
    support.send_command(
        pleb,
        "/help",
        chat_id=support.ADMIN_USER_ID,
        chat_type="private",
        username=STRANGER,
    )
    pleb.bot.set_my_commands.assert_not_called()
    scope = pleb.bot.delete_my_commands.call_args.kwargs["scope"]
    assert json.loads(scope.to_json()) == {
        "type": "chat",
        "chat_id": support.ADMIN_USER_ID,
    }


def test_help_in_a_group_leaves_the_menu_alone(app):
    support.send_command(app, "/help", username=STRANGER)
    app.bot.set_my_commands.assert_not_called()
    app.bot.delete_my_commands.assert_not_called()


def test_the_menu_is_kept_when_telegram_cannot_be_asked(app):
    """Not knowing is no reason to take an admin's menu away."""
    app.bot.get_chat_member.side_effect = RuntimeError("timeout")
    support.send_command(
        app,
        "/help",
        chat_type="private",
        username=STRANGER,
    )
    app.bot.set_my_commands.assert_not_called()
    app.bot.delete_my_commands.assert_not_called()
    support.assert_said(app, "/alive")
