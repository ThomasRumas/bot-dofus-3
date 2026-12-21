"""Window geometry: a discovered window and window-relative -> screen coordinate conversion.

Pure data + conversion — window *discovery* (pygetwindow IO) lives in
:mod:`bot_dofus_3.infrastructure.window`.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Window"]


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
