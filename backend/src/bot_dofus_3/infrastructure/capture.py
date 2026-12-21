"""Capture the Dofus client window as a PIL image.

Screenshots the discovered Dofus window's client area. The returned image's
origin ``(0, 0)`` is the window's top-left corner, so pixel coordinates are
window-relative — the same coordinate space :class:`DofusClient` ``click`` and
``hover`` use. Pure IO wrapper around ``pyautogui.screenshot``; all window
discovery lives in :mod:`bot_dofus_3.infrastructure.window`.
"""

from __future__ import annotations

import pyautogui
from PIL import Image

from bot_dofus_3.infrastructure.window import find_dofus_window

__all__ = ["capture_window"]


def capture_window(title_contains: str = "Dofus") -> Image.Image:
    """Grab the Dofus window client area and return it as a PIL RGB image."""
    window = find_dofus_window(title_contains)
    image = pyautogui.screenshot(
        region=(int(window.left), int(window.top), int(window.width), int(window.height))
    )
    return image.convert("RGB")
