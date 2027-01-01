# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Notices when the bot is running but no longer doing anything (#119).

Two things have to keep going: the loop that asks telegram for updates and
the thread that runs the scheduled jobs. Both report in with
`Watchdog.beat`. As long as both do, a file is touched, which is what the
container's health check looks at:

    python -m leistungsbot.health

Importing this must not need a configuration, the check runs without one.
"""

from __future__ import annotations

import tempfile
import threading
import time
from pathlib import Path

PARTS = ("polling", "scheduler")

#: How long a part may stay silent, in seconds. A job holds up the scheduler
#: for as long as it runs, and telegram being gone for a minute is normal.
MAX_AGE = 600
#: Seconds between two looks
INTERVAL = 30

HEARTBEAT = Path(tempfile.gettempdir()) / "leistungsbot-heartbeat"


class Watchdog:
    def __init__(
        self,
        on_hang,
        file: Path = HEARTBEAT,
        max_age: float = MAX_AGE,
        clock=time.monotonic,
    ) -> None:
        """! @param on_hang Called with the names of the silent parts"""
        self.on_hang = on_hang
        self.file = file
        self.max_age = max_age
        self.clock = clock
        # starting up counts as a sign of life
        self.beats = {part: clock() for part in PARTS}

    def beat(self, part: str) -> None:
        self.beats[part] = self.clock()

    def check(self) -> bool:
        """! @returns Whether everything is still going"""
        now = self.clock()
        stuck = [
            part
            for part, beat in self.beats.items()
            if now - beat > self.max_age
        ]
        if stuck:
            self.file.unlink(missing_ok=True)
            self.on_hang(stuck)
            return False
        self.file.touch()
        return True

    def run(self) -> None:
        while self.check():
            time.sleep(INTERVAL)

    def start(self) -> None:
        threading.Thread(
            target=self.run,
            name="watchdog",
            daemon=True,
        ).start()


def is_healthy(file: Path = HEARTBEAT) -> bool:
    """! Whether the watchdog has touched its file recently"""
    try:
        age = time.time() - file.stat().st_mtime
    except FileNotFoundError:
        return False
    return age < 4 * INTERVAL


if __name__ == "__main__":
    raise SystemExit(0 if is_healthy() else 1)
