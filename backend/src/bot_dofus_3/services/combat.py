"""Detect an in-progress combat from the red / blue positioning cells.

When a fight starts, Dofus paints the combat board with saturated red (enemy) and
blue (player) diamond cells on the isometric grid. Those are far more saturated than
any normal map decoration, so a brightness/saturation threshold + connected-component
size filter reliably flags a combat. Pure image analysis — no IO.
"""

from __future__ import annotations

import numpy as np
from PIL import Image
from scipy import ndimage

__all__ = ["detect_combat"]

#: 8-connectivity so the diamond cells stay in one component.
_EIGHT = np.ones((3, 3), dtype=int)


def _largest_component(mask: np.ndarray) -> int:
    labels, count = ndimage.label(mask, structure=_EIGHT)
    if count == 0:
        return 0
    return max(int((labels == label).sum()) for label in range(1, count + 1))


def detect_combat(image: Image.Image, min_size: int = 300) -> bool:
    """True when a combat board (large red AND large blue cell clusters) is present."""
    rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    red = (r > 150) & (g < 100) & (b < 100)
    blue = (b > 150) & (r < 100) & (g < 140)
    return _largest_component(red) >= min_size and _largest_component(blue) >= min_size
