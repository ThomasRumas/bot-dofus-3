"""Feature 007: Dofus window discovery + coordinate conversion.

Locate the Dofus client window and convert window-relative pixel coordinates to
absolute screen coordinates. This module is deliberately free of any pyautogui IO
and window focus/move (feature 008); it only discovers the window and maps points.

On this macOS environment ``pygetwindow`` exposes only ``getAllTitles()`` (a list of
title strings) and ``getWindowGeometry(title)`` -> ``(x, y, width, height)``; it does
NOT expose ``getWindowsWithTitle``. We rely on exactly those two functions.
"""

from __future__ import annotations

from dataclasses import dataclass

import pygetwindow as gw

__all__ = [
    "DofusWindowNotFound",
    "Window",
    "find_dofus_window",
]


class DofusWindowNotFound(Exception):
    """Raised when no window title matches the requested search substring."""


@dataclass
class Window:
    """A discovered window and its absolute screen geometry.

    ``left`` / ``top`` are the absolute screen position of the window's top-left
    corner; ``width`` / ``height`` are its size. Coordinates are stored as ints.
    """

    title: str
    left: int
    top: int
    width: int
    height: int

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        """Convert a window-relative point to absolute screen coordinates.

        The window-relative origin is the window's top-left corner, so the absolute
        point is ``(left + x, top + y)``. Values are coerced to ``int``.
        """
        return (int(self.left) + int(x), int(self.top) + int(y))


def find_dofus_window(
    title_contains: str = "Dofus",
    release_marker: str = "- Release",
) -> Window:
    """Discover the Dofus client window by its title.

    Prefers a window whose stripped title starts with ``title_contains`` and ends with
    ``release_marker`` (e.g. "... - Release"); otherwise falls back to the first
    case-insensitive substring match. Raises :class:`DofusWindowNotFound` when no title
    contains ``title_contains``.
    """
    titles = gw.getAllTitles()
    needle = title_contains.lower()
    candidates = [t for t in titles if t and needle in t.lower()]
    if not candidates:
        raise DofusWindowNotFound(f"No window title contains {title_contains!r}")

    marker = release_marker.lower()
    preferred = [
        t
        for t in candidates
        if t.strip().lower().startswith(needle) and t.strip().lower().endswith(marker)
    ]
    chosen = preferred[0] if preferred else candidates[0]

    x, y, width, height = gw.getWindowGeometry(chosen)
    return Window(chosen, int(x), int(y), int(width), int(height))
