"""Feature 007: Dofus window discovery.

Locate the Dofus client window. This module is deliberately free of any pyautogui IO
and window focus/move (feature 008); it only discovers the window. The ``Window``
value object itself lives in :mod:`bot_dofus_3.domain.window`.

On this macOS environment ``pygetwindow`` exposes only ``getAllTitles()`` (a list of
title strings) and ``getWindowGeometry(title)`` -> ``(x, y, width, height)``; it does
NOT expose ``getWindowsWithTitle``. We rely on exactly those two functions.
"""

from __future__ import annotations

import pygetwindow as gw

from bot_dofus_3.domain.window import Window

__all__ = [
    "DofusWindowNotFound",
    "find_dofus_window",
]


class DofusWindowNotFound(Exception):
    """Raised when no window title matches the requested search substring."""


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
