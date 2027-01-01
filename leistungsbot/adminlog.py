# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Which admin commands leave a trace in the admin log (#128).

An entry is written by `Helper.log_action`, after the action has succeeded,
under the name of the command it belongs to.
"""

from __future__ import annotations

LOGGED = frozenset(
    {
        "message",
        "leistungspoll",
        "konkurrenzpoll",
        "zusatzpoll",
        "jahrespoll",
        "close_jahrespoll",
        "closepoll",
        "sneaky_closepoll",
        "purge",
        "sendreminder",
        "switcheroo",
        "remove_location",
        "backup",
        "noshow",
        "mitglied",
        "mitglieder",
        "set_vorstand",
        "bezahlt",
    },
)

#: Admin commands that change nothing
READ_ONLY = frozenset(
    {"adminlog", "antraege", "kassa", "slideshow", "testmodus"},
)

#: The two actions without a command of their own: the button under the
#: reservation message, and publishing what the nomination decided
RESERVED = "reserviert"
JAHRESLEISTUNGSTAG = "jahresleistungstag"
#: The vote that decided about an application
BEITRITT = "beitritt"
#: What only the owner console does, and the bot leaving a group by itself
LOGIN = "konsole"
ACCESS = "zugriff"
GROUP = "gruppe"


def describe(entry: dict, dateformat: str) -> str:
    """! One line of /adminlog"""
    who = entry["name"] or "Scheduler"
    details = ", ".join(
        f"{key}: {', '.join(value) if isinstance(value, list) else value}"
        for key, value in entry["details"].items()
        if value not in (None, [])
    )
    when = entry["at"].strftime(f"{dateformat} %H:%M")
    line = f"{when} {who}: {entry['action']}"
    return f"{line} ({details})" if details else line
