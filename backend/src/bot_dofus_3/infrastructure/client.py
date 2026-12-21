"""Feature 008: Dofus client control (pyautogui IO).

One class drives the running Dofus client: click a window-relative pixel and move via
keyboard shortcuts. This layer owns all pyautogui IO. It composes the window service
(feature 007) for coordinate conversion and the movement model (feature 006) for
direction -> shortcut resolution.

No auto-focus: ``move`` only sends keys to the foreground application and never touches
the window; only ``click`` needs the window (to convert a window-relative point to an
absolute screen coordinate).
"""

from __future__ import annotations

from collections.abc import Callable

import pyautogui

from bot_dofus_3.domain.movement import Direction, Map
from bot_dofus_3.domain.window import Window
from bot_dofus_3.infrastructure.logger import Logger
from bot_dofus_3.infrastructure.window import find_dofus_window

__all__ = ["DofusClient"]

WindowFinder = Callable[..., Window]


class DofusClient:
    """Drive the Dofus client: click window-relative points, move via hotkeys.

    Dependencies are injectable so ``click`` can be unit-tested without a real window
    and without the Dofus client running.
    """

    def __init__(
        self,
        movements: Map | None = None,
        window_finder: WindowFinder = find_dofus_window,
        title_contains: str = "Dofus",
        logger: Logger | None = None,
    ) -> None:
        self._movements = movements if movements is not None else Map()
        self._window_finder = window_finder
        self._title_contains = title_contains
        self._logger = logger

    def click(self, x: int, y: int) -> tuple[int, int]:
        """Click the window-relative point ``(x, y)``; return the absolute coords.

        Resolves the Dofus window via the injected finder (no focus performed),
        converts the point to absolute screen coordinates through
        :meth:`Window.to_screen`, and issues ``pyautogui.click``.

        Raises :class:`DofusWindowNotFound` when the finder cannot locate the window.
        """
        window = self._window_finder(title_contains=self._title_contains)
        screen_x, screen_y = window.to_screen(x, y)
        if self._logger is not None:
            self._logger.log(f"CLICK window=({x},{y}) screen=({screen_x},{screen_y})")
        # pyautogui.click posts mouseDown+mouseUp back-to-back (no hold), which the
        # Dofus client can miss. Press, hold ~50 ms, release — mouseDown also moves
        # the cursor to the point, so no separate moveTo is needed.
        pyautogui.mouseDown(screen_x, screen_y, button="left")
        pyautogui.sleep(0.05)
        pyautogui.mouseUp(screen_x, screen_y, button="left")
        return (screen_x, screen_y)

    def move(self, direction: Direction) -> None:
        """Send the shortcut combo bound to ``direction`` as a hotkey.

        Resolves the direction to its ordered key combo via the movement map and issues
        ``pyautogui.hotkey(*combo)`` (modifier first). Does NOT focus the window; keys
        are sent to the foreground application. Raises ``KeyError`` if the direction has
        no bound combo.
        """
        combo = self._movements.keys_for(direction)
        if self._logger is not None:
            self._logger.log(f"MOVE {direction.name} -> {','.join(combo)}")
        pyautogui.hotkey(*combo)

    def key_down(self, key: str) -> None:
        """Hold a key down, sent to the foreground application.

        Used for hold-to-reveal keys such as ``y`` (interactive halos), which
        stay visible only while the key is pressed. Does NOT focus the window;
        keys go to whatever is focused.
        """
        if self._logger is not None:
            self._logger.log(f"KEY_DOWN {key}")
        pyautogui.keyDown(key)

    def key_up(self, key: str) -> None:
        """Release a key held by :meth:`key_down`."""
        if self._logger is not None:
            self._logger.log(f"KEY_UP {key}")
        pyautogui.keyUp(key)

    def hover(self, x: int, y: int) -> tuple[int, int]:
        """Move the mouse to the window-relative point ``(x, y)``.

        Resolves the window via the injected finder, converts to absolute screen
        coordinates through :meth:`Window.to_screen`, and issues
        ``pyautogui.moveTo``. Returns the absolute coords. Raises
        :class:`DofusWindowNotFound` when the finder cannot locate the window.
        """
        window = self._window_finder(title_contains=self._title_contains)
        screen_x, screen_y = window.to_screen(x, y)
        if self._logger is not None:
            self._logger.log(f"HOVER window=({x},{y}) screen=({screen_x},{screen_y})")
        pyautogui.moveTo(screen_x, screen_y)
        return (screen_x, screen_y)
