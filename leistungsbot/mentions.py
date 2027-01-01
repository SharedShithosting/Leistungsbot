# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Talking to people by name, also to the ones without a username."""

from __future__ import annotations

import html

from leistungsbot.rows import Leistungstag

#: What `text_for` puts a text into
PARSE_MODE = "HTML"


def mention(member: dict) -> str:
    """! A link telegram turns into a notification, as HTML"""
    name = html.escape(member["name"])
    return f'<a href="tg://user?id={member["user_id"]}">{name}</a>'


def mentions(members: list[dict]) -> str:
    return ", ".join(mention(member) for member in members)


def reminder(db, leistungstag: Leistungstag, text: str) -> str | None:
    """! A reminder that calls out who has not voted yet (#115)

    @param text What to say, as HTML
    @returns `text` on its own when the bot does not know who is missing,
             and `None` when nobody is
    """
    missing = db.getMissingVoters(leistungstag.key)
    if missing is None:
        return text
    if not missing:
        return None
    return f"{text}\n\nVo eich föht nu a Stimm: {mentions(missing)}"
