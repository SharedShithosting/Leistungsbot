"""Capture real log records for the owner `/botlogs` command.

A rotating file handler on the persistent data volume (`/data` in the
container) keeps the full log across restarts. A small in-memory ring buffer
always exists so `/botlogs` also works before any file handler was set up.
"""

from __future__ import annotations

import collections
import logging
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from leistungsbot.group_registry import data_dir

LOG_FILE_NAME = "leistungsbot.log"
MAX_BUFFER_LINES = 2000
MAX_READ_BYTES = 512 * 1024

_LOCK = threading.Lock()
_BUFFER: collections.deque[str] = collections.deque(maxlen=MAX_BUFFER_LINES)


class _RingBufferHandler(logging.Handler):
    """Keep the most recent formatted log records in memory."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:
            return
        with _LOCK:
            _BUFFER.append(line)


_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_ring_handler = _RingBufferHandler(
    level=logging.INFO,
)
_ring_handler.setFormatter(logging.Formatter(_LOG_FORMAT))
_ring_handler._leistungsbot_ring = True  # type: ignore[attr-defined]

# Attaching any root handler suppresses logging's lastResort stderr handler,
# which is what used to make errors visible in `docker logs`. Keep a stderr
# handler alongside the ring buffer so they still reach the container log.
# INFO keeps telebot's DEBUG message payloads out of stderr as well.
_stream_handler = logging.StreamHandler()
_stream_handler.setLevel(logging.INFO)
_stream_handler.setFormatter(logging.Formatter(_LOG_FORMAT))
_stream_handler._leistungsbot_stream = True  # type: ignore[attr-defined]


def ensure_ring_handler() -> None:
    """Attach the in-memory and stderr log handlers to the root logger once."""
    root = logging.getLogger()
    if root.level > logging.INFO:
        root.setLevel(logging.INFO)
    with _LOCK:
        if not any(
            getattr(h, "_leistungsbot_ring", False) for h in root.handlers
        ):
            root.addHandler(_ring_handler)
        if not any(
            getattr(h, "_leistungsbot_stream", False) for h in root.handlers
        ):
            root.addHandler(_stream_handler)


def setup_file_logging() -> Path:
    """Add (once per path) a rotating log file next to the SQLite database."""
    ensure_ring_handler()
    path = data_dir() / LOG_FILE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    target = str(path)
    for handler in root.handlers:
        if getattr(handler, "_leistungsbot_file", False):
            if getattr(handler, "baseFilename", None) == target:
                return path
            root.removeHandler(handler)
            handler.close()
    handler = RotatingFileHandler(
        target,
        maxBytes=1_048_576,
        backupCount=3,
        encoding="utf-8",
    )
    # telebot's logger is DEBUG and logs full message text. The file is sent
    # out by /botlogs, so it must never contain that debug stream.
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    handler._leistungsbot_file = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    return path


def teardown_file_logging() -> None:
    """Close and detach the rotating file handler (used by tests)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_leistungsbot_file", False):
            root.removeHandler(handler)
            handler.close()


def read_logs() -> str:
    """Return recent log text from the data volume file or memory buffer."""
    path = data_dir() / LOG_FILE_NAME
    try:
        if path.is_file() and path.stat().st_size > 0:
            with path.open("rb") as handle:
                data = handle.read()
            return data[-MAX_READ_BYTES:].decode("utf-8", errors="replace")
    except OSError:
        pass
    with _LOCK:
        return "\n".join(list(_BUFFER))
