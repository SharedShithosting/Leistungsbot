# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Conversation state, and what is remembered per user.

Its own module so the handler mixins in `leistungsbot.handlers` can name a
state without importing `Bot`, which imports them.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from typing import TYPE_CHECKING

from telebot.handler_backends import State
from telebot.handler_backends import StatesGroup

if TYPE_CHECKING:
    from leistungsbot.BotHelper import PersistantLeistungsTagPoller
    from leistungsbot.rows import Leistungstag


class LeistungsState(StatesGroup):
    # Just name variables differently
    normalLocation = (
        State()
    )  # creating instances of State class is enough from now
    konkurrenzLocation = State()
    zusatzLocation = State()
    searchLocation = State()
    purgeLeistungstag = State()
    historyLeistungstag = State()
    remindePoll = State()
    closePoll = State()
    sneakyClosePoll = State()
    removeLocation = State()
    genericLeistungsmessage = State()
    switcherooLeistungstagNumber = State()
    switcherooAlternateLocation = State()
    contactMessage = State()
    applicationMessage = State()


@dataclass
class UserContext:
    """! One user's half finished workflow

    `poller` used to be `LeistungsBot.poller`, a single attribute shared by
    the whole bot: whoever ran /leistungspoll last owned it, and a second
    person starting a poll silently took it away from the first. That is
    #14. It is keyed by user here, like `leistungstag` always was.

    Reach for it through `LeistungsBot.context_of`, which takes either a
    Message or a CallbackQuery.
    """

    poller: PersistantLeistungsTagPoller | None = None
    #: The one /switcheroo is moving
    leistungstag: Leistungstag | None = None
    #: The moons given so far, by leistungstag and criterion. Written down
    #: once they press the button that says so.
    ratings: dict[int, dict[str, int]] = field(default_factory=dict)
    #: Held while a rating changes and its message is redrawn. Two quick taps
    #: are two threads, and the older picture must not come last.
    rating: threading.Lock = field(default_factory=threading.Lock)
    #: Scratch file ids this user has open, see `Helper.store_to_rand_file`.
    #: Only `load_from_rand_file` used to delete one, so a search nobody
    #: approved and a preview somebody rejected stayed in the temp directory
    #: for good. Tracking them here is what lets `process_cancel` clean up
    #: after a workflow that was abandoned rather than finished (#97).
    scratch_ids: set[int] = field(default_factory=set)
    #: When they wrote to the admins, see `handlers.kontakt`
    contacted: list[datetime] = field(default_factory=list)
