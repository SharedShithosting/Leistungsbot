# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Who runs the bot: the maintenance commands and the owner console."""

from __future__ import annotations

import logging

from leistungsbot import leistungs_config as lc


def ids() -> tuple[int, ...]:
    """! The telegram user ids from the configuration"""
    return lc.config.get("owner_ids") or ()


def is_owner(user) -> bool:
    """! @param user Whoever sent something, a `telebot.types.User`

    By their name only while there are no ids: a name can be given up, and
    then somebody else can have it.
    """
    if ids():
        return user.id in ids()
    return user.username in (lc.config.get("usernames") or ())


def warn_about_names() -> None:
    if lc.config.get("usernames") and not ids():
        logging.warning(
            "`usernames` is deprecated, somebody else can get hold of a "
            "name. Set `owner_ids` to the telegram user ids instead.",
        )
