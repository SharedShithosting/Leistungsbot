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
    },
)

#: Admin commands that change nothing
READ_ONLY = frozenset({"adminlog"})

#: The one action without a command: the button under the reservation message
RESERVED = "reserviert"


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
