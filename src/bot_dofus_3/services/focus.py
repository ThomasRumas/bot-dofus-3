"""Feature 012: generic cross-platform focus service.

macOS focuses via AppleScript ``tell application "<name>" to activate`` (switches the
virtual Space and gives keyboard focus with no in-game interaction). Windows is prepared
as an extension point (factory raises ``NotImplementedError`` until implemented).

The target application name is configurable; the per-platform *mechanism* is abstracted
behind :class:`FocusService` and selected by :func:`get_focus_service`, so a Windows
backend can be added later without touching callers. Stdlib only.
"""

from __future__ import annotations

import subprocess
import sys
from abc import ABC, abstractmethod

__all__ = ["AppleScriptFocusService", "FocusService", "get_focus_service"]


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


def get_focus_service(application: str = "Dofus") -> FocusService:
    """Factory: pick the platform focus implementation.

    darwin -> AppleScriptFocusService. win32 -> NotImplementedError (planned, not yet implemented).
    other -> OSError.
    """
    if sys.platform == "darwin":
        return AppleScriptFocusService(application)
    if sys.platform == "win32":
        raise NotImplementedError("Windows focus service not implemented yet (planned).")
    raise OSError(f"Unsupported platform: {sys.platform!r}")
