# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Who does what in the Verein (#55)."""

from __future__ import annotations

from enum import IntEnum


class Role(IntEnum):
    """Stored as its number, so the numbers have to stay as they are."""

    OBMANN = 1
    OBMANN_STV = 2
    SCHRIFTFUEHRER = 3
    SCHRIFTFUEHRER_STV = 4
    KASSIER = 5
    KASSIER_STV = 6
    IT = 7
    IT_STV = 8
    RECHNUNGSPRUEFER = 9

    @property
    def title(self) -> str:
        return TITLES[self]

    @property
    def shared(self) -> bool:
        """Whether several people hold it at once"""
        return self is Role.RECHNUNGSPRUEFER


TITLES = {
    Role.OBMANN: "Obmann/Obfrau",
    Role.OBMANN_STV: "Stellvertreter/in (Obmann/Obfrau)",
    Role.SCHRIFTFUEHRER: "Schriftführer/in",
    Role.SCHRIFTFUEHRER_STV: "Stellvertreter/in (Schriftführer/in)",
    Role.KASSIER: "Kassier/in",
    Role.KASSIER_STV: "Stellvertreter/in (Kassier/in)",
    Role.IT: "IT-Beauftragte/r",
    Role.IT_STV: "Stellvertreter/in (IT-Beauftragte/r)",
    Role.RECHNUNGSPRUEFER: "Rechnungsprüfer/in",
}
