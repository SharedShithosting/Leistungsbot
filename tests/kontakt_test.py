# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""/kontakt: visitors of the website write to the admin group."""

from __future__ import annotations

from datetime import datetime
from datetime import timedelta

import pytest

from leistungsbot.handlers import kontakt
from leistungsbot.states import UserContext
from tests import support

VISITOR = 77


def write(app, text, user_id=VISITOR):
    return support.send_command(
        app,
        text,
        user_id=user_id,
        chat_id=user_id,
        chat_type="private",
        username=None,
    )


def forwarded(app) -> list[tuple]:
    return [call.args for call in app.bot.forward_message.call_args_list]


@pytest.mark.parametrize("start", ["/kontakt", "/start kontakt"])
def test_a_message_reaches_the_admin_group(app, start):
    write(app, start)
    message = write(app, "Derf i beitreten?")

    assert forwarded(app) == [
        (support.LEISTUNGSADMIN_ID, VISITOR, message.message_id),
    ]
    support.assert_said(app, f"tg://user?id={VISITOR}")
    support.assert_said(app, "is bei de Admins")
    support.assert_no_dev_error(app)


def test_only_one_message_is_passed_on(app):
    write(app, "/kontakt")
    write(app, "Derf i beitreten?")
    write(app, "Und des a nu")

    assert len(forwarded(app)) == 1


def test_cancel_passes_nothing_on(app):
    write(app, "/kontakt")
    write(app, "/cancel")
    write(app, "Doch ned")

    assert forwarded(app) == []


def test_it_is_for_private_chats(app):
    support.send_command(app, "/kontakt")
    support.send_command(app, "Derf i beitreten?")

    support.assert_said(app, "privat")
    assert forwarded(app) == []


def test_nobody_floods_the_admins(app):
    for _ in range(kontakt.LIMIT + 1):
        write(app, "/kontakt")
        write(app, "Kauf Uhren!")

    assert len(forwarded(app)) == kontakt.LIMIT
    support.assert_said(app, "Loss eana a bissl Zeit")

    # somebody else is not held up by that
    write(app, "/kontakt", user_id=78)
    write(app, "Servas", user_id=78)
    assert len(forwarded(app)) == kontakt.LIMIT + 1


def test_the_limit_ends(app):
    long_ago = datetime.now() - kontakt.WINDOW - timedelta(minutes=1)
    app.user_context[VISITOR] = UserContext(
        contacted=[long_ago] * kontakt.LIMIT,
    )

    write(app, "/kontakt")
    write(app, "Derf i beitreten?")

    assert len(forwarded(app)) == 1


def test_a_message_that_got_lost_is_not_confirmed(app):
    app.bot.forward_message.side_effect = RuntimeError("no such chat")

    write(app, "/kontakt")
    write(app, "Derf i beitreten?")

    support.assert_said(app, "An error occurred")
    support.assert_not_said(app, "is bei de Admins")
