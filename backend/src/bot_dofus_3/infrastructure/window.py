"""Feature 007: Dofus window discovery.

Locate the Dofus client window. This module is deliberately free of any pyautogui IO
and window focus/move (feature 008); it only discovers the window. The ``Window``
value object itself lives in :mod:`bot_dofus_3.domain.window`.

``pygetwindow`` (0.0.9) ships two backends that do NOT expose the same API:

- macOS (Quartz): ``getAllTitles()`` and ``getWindowGeometry(title)`` -> ``(x, y, w, h)``.
- Windows (ctypes/user32): ``getAllTitles()`` and ``getWindowsWithTitle(title)`` ->
  window objects with ``.left/.top/.width/.height``; there is NO ``getWindowGeometry``.

Title selection is shared (:func:`_choose_title`); only the geometry step branches on
the platform. :func:`choose_dofus_title` exposes the chosen title without geometry —
the focus service uses it so focus and discovery always target the same window.
"""

from __future__ import annotations

import sys

import pygetwindow as gw

from bot_dofus_3.domain.window import Window

__all__ = [
    "DofusWindowNotFound",
    "choose_dofus_title",
    "find_dofus_window",
]


class DofusWindowNotFound(Exception):
    """Raised when no window title matches the requested search substring."""


def _choose_title(titles: list[str], title_contains: str, release_marker: str) -> str:
    """Pick one title: prefer startswith ``title_contains`` + endswith ``release_marker``.

    Otherwise the first case-insensitive substring match wins. Raises
    :class:`DofusWindowNotFound` when no title contains ``title_contains``.
    """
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
    return preferred[0] if preferred else candidates[0]


def choose_dofus_title(
    title_contains: str = "Dofus",
    release_marker: str = "- Release",
) -> str:
    """The title :func:`find_dofus_window` would choose, without any geometry IO."""
    return _choose_title(gw.getAllTitles(), title_contains, release_marker)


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
    chosen = choose_dofus_title(title_contains, release_marker)
    if sys.platform == "win32":
        # The pygetwindow win32 backend has no getWindowGeometry. getWindowsWithTitle
        # substring-matches visible windows, so the exact chosen title always matches
        # (at least itself) and the first hit wins — same semantics as the macOS path.
        windows = gw.getWindowsWithTitle(chosen)
        if not windows:
            raise DofusWindowNotFound(f"Window {chosen!r} vanished before geometry")
        window = windows[0]
        x, y, width, height = window.left, window.top, window.width, window.height
    else:
        x, y, width, height = gw.getWindowGeometry(chosen)
    return Window(chosen, int(x), int(y), int(width), int(height))
