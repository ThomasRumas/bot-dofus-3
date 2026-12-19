"""Feature: bidirectional, resolution-independent isometric cell <-> pixel mapper.

The Dofus 3 playable map is a staggered isometric grid of 560 diamond cells
(``0..559``): 14 columns and 40 half-rows, where odd half-rows are shifted right
by half a cell width. This module converts a ``cellId`` to window pixel
coordinates and back, for any window size, by fitting the native playable aspect
ratio (``1270 x 876``) inside the usable viewport (window minus UI chrome).

Forward mapping uses scale-invariant normalized coordinates ``(u, v)``; the
inverse uses diamond (Manhattan) geometry in cell units. Pure math — no IO.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["DofusGridMapper", "ViewportConfig"]

#: Native playable aspect ratio (1270 x 876 px), the reference the grid is fitted to.
R_NATIVE = 1270 / 876
COLS = 14
ROWS = 40
CELLS = COLS * ROWS  # 560


@dataclass
class ViewportConfig:
    """Window size plus proportional UI-chrome insets.

    ``title_bar_ratio`` / ``bottom_hud_ratio`` are fractions of the window height
    removed from the top (OS title bar) and bottom (spell/chat HUD) respectively.
    """

    width: float
    height: float
    title_bar_ratio: float = 0.02
    bottom_hud_ratio: float = 0.13

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("width and height must be positive")
        if not (0 <= self.title_bar_ratio <= 1) or not (0 <= self.bottom_hud_ratio <= 1):
            raise ValueError("inset ratios must be in [0, 1]")
        if self.title_bar_ratio + self.bottom_hud_ratio >= 1:
            raise ValueError("UI insets must leave a positive usable viewport")


class DofusGridMapper:
    """Maps ``cellId`` <-> window pixels for a given :class:`ViewportConfig`.

    The active playable rectangle ``(x0, y0, w_map, h_map)`` is computed once at
    construction by fitting :data:`R_NATIVE` inside the usable viewport (pillarbox
    or letterbox). Assumes the default 100% in-game camera zoom.
    """

    def __init__(self, config: ViewportConfig) -> None:
        self.config = config
        x_avail = 0.0
        y_avail = config.height * config.title_bar_ratio
        w_avail = config.width
        h_avail = config.height * (1 - config.title_bar_ratio - config.bottom_hud_ratio)

        if w_avail / h_avail > R_NATIVE:  # wider than native -> pillarbox
            self.h_map = h_avail
            self.w_map = h_avail * R_NATIVE
            self.x0 = x_avail + (w_avail - self.w_map) / 2
            self.y0 = y_avail
        else:  # narrower than native -> letterbox
            self.w_map = w_avail
            self.h_map = w_avail / R_NATIVE
            self.x0 = x_avail
            self.y0 = y_avail + (h_avail - self.h_map) / 2

        self._w_cell = self.w_map / 14.5
        self._h_cell = self.h_map / 20.5

    def cell_to_pixel(self, cell_id: int) -> tuple[float, float]:
        """Return the window pixel center of ``cell_id`` (raises :class:`ValueError` out of range)."""
        if cell_id < 0 or cell_id >= CELLS:
            raise ValueError(f"cell_id must be in 0..{CELLS - 1}, got {cell_id}")
        row, col = divmod(cell_id, COLS)
        stagger = row % 2
        u = (col + 0.5 + 0.5 * stagger) / 14.5
        v = (row + 1) / 41.0
        return (self.x0 + u * self.w_map, self.y0 + v * self.h_map)

    def pixel_to_cell(self, x: float, y: float) -> int | None:
        """Return the cell id containing ``(x, y)``, or ``None`` if outside the map."""
        if x < self.x0 or x > self.x0 + self.w_map or y < self.y0 or y > self.y0 + self.h_map:
            return None
        g_x = (x - self.x0) / self._w_cell
        g_y = (y - self.y0) / self._h_cell

        row_approx = round(2 * g_y - 1)
        best_dist = float("inf")
        best_cell: int | None = None
        for r in range(max(0, row_approx - 1), min(ROWS - 1, row_approx + 1) + 1):
            stagger = r % 2
            c = round(g_x - 0.5 - 0.5 * stagger)
            if not (0 <= c <= COLS - 1):
                continue
            c_x = c + 0.5 + 0.5 * stagger
            c_y = (r + 1) / 2.0
            dist = abs(g_x - c_x) + abs(g_y - c_y)
            if dist <= 0.5 and dist < best_dist:
                best_dist = dist
                best_cell = r * COLS + c
        return best_cell
