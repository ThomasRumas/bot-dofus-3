"""Feature 012: generic cross-platform focus service.

macOS focuses via AppleScript ``tell application "<name>" to activate`` (switches the
virtual Space and gives keyboard focus with no in-game interaction). Windows focuses via
pygetwindow's win32 backend (``Win32Window.activate`` -> user32 ``SetForegroundWindow``),
choosing the window with the same title rules as discovery so focus and clicks always
target the same window.

The target application name is configurable; the per-platform *mechanism* is abstracted
behind :class:`FocusService` and selected by :func:`get_focus_service`.
"""

from __future__ import annotations

import subprocess
import sys
from abc import ABC, abstractmethod

import pygetwindow as gw

from bot_dofus_3.infrastructure.window import choose_dofus_title

__all__ = [
    "AppleScriptFocusService",
    "FocusService",
    "Win32FocusService",
    "get_focus_service",
]


class FocusService(ABC):
    """Bring a target application to the foreground and give it keyboard focus."""

    @abstractmethod
    def focus(self) -> None:
        """Focus the target application."""


class AppleScriptFocusService(FocusService):
    """macOS focus via AppleScript. ``application`` is configurable (default "Dofus")."""

    def __init__(self, application: str = "Dofus") -> None:
        self._application = application

    def focus(self) -> None:
        script = f'tell application "{self._application}" to activate'
        proc = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to focus {self._application!r}: {proc.stderr.strip()}")


class Win32FocusService(FocusService):
    """Windows focus via pygetwindow's win32 backend (user32 ``SetForegroundWindow``).

    The window is chosen with the same title rules as discovery
    (:func:`bot_dofus_3.infrastructure.window.choose_dofus_title`), so the focused
    window is the one the harvest run will click on. ``activate()`` raises when the OS
    refuses the foreground switch.

    shortcut: plain SetForegroundWindow is refused by the Windows foreground lock when
    another application holds the focus (the taskbar button flashes instead); the run
    then ends in state ``error``. If field runs show repeated refusals, upgrade to the
    AttachThreadInput trick (attach to the current foreground thread, SetForegroundWindow,
    detach).
    """

    def __init__(self, application: str = "Dofus") -> None:
        self._application = application

    def focus(self) -> None:
        title = choose_dofus_title(self._application)
        # getWindowsWithTitle only exists in pygetwindow's win32 backend; ty resolves
        # the package for the current platform (darwin), where the member is absent.
        windows = gw.getWindowsWithTitle(title)  # ty: ignore[unresolved-attribute]
        if not windows:
            raise RuntimeError(
                f"Failed to focus {self._application!r}: no visible window titled {title!r}"
            )
        windows[0].activate()


def get_focus_service(application: str = "Dofus") -> FocusService:
    """Factory: pick the platform focus implementation.

    darwin -> AppleScriptFocusService. win32 -> Win32FocusService.
    other -> OSError.
    """
    if sys.platform == "darwin":
        return AppleScriptFocusService(application)
    if sys.platform == "win32":
        return Win32FocusService(application)
    raise OSError(f"Unsupported platform: {sys.platform!r}")
