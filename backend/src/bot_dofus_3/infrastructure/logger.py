"""Generic logger (plain-string messages).

A minimal, dependency-free logger used to record actions across the bot. It logs a
single timestamped line per call and outputs to stdout by default, or appends to a file
when a sink path is given. No log levels or formatting options -- just a string in, a
timestamped line out.
"""

from __future__ import annotations

from datetime import datetime
from os import PathLike
from pathlib import Path

__all__ = ["Logger"]


class Logger:
    """Log plain-string messages as timestamped lines.

    ``sink=None`` writes to stdout via :func:`print`. Otherwise each line is appended to
    the file at ``sink`` (its parent directory is created if missing). ``log`` returns the
    exact line it wrote so callers can chain/assert on it.

    shortcut: deviation — the stdout sink uses print() although the observability rule
    allows print only in bootstrap.py; this class IS the bot's log sink (the LoggerLike
    port), dependency-free by design. When a logging provider is adopted, route the
    default sink through it instead.
    """

    def __init__(
        self,
        sink: str | PathLike[str] | None = None,
    ) -> None:
        self._sink: str | PathLike[str] | None = sink

    def log(self, message: str) -> str:
        """Write ``"<timestamp> <message>"`` and return the line.

        Appends to the file sink (or prints to stdout when ``sink`` is ``None``).
        """
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}"
        if self._sink is None:
            print(line)
        else:
            path = Path(self._sink)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        return line
