"""Detect the white interactive-element halos (the in-game "Y" overlay).

Pressing ``Y`` in Dofus outlines every interactive element with a bright white
halo. This module finds those halos in a captured window image so the harvest
loop knows where to hover. Detection is brightness threshold + connected
components (``scipy.ndimage``). False positives are filtered downstream by the
OCR resource-name match, so a slightly loose threshold is acceptable.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage

__all__ = ["Halo", "detect_halos"]

#: 8-connectivity so thin outline halos stay in one component.
_EIGHT_NEIGHBOURS = np.ones((3, 3), dtype=int)


@dataclass(frozen=True)
class Halo:
    """One detected halo: its centre (window-relative) and pixel size."""

    x: int
    y: int
    size: int


def detect_halos(image: Image.Image, threshold: int = 220, min_size: int = 30) -> list[Halo]:
    """Return the white halo clusters in ``image`` as window-relative centres.

    A pixel counts as halo-white when every RGB channel is at least
    ``threshold`` (near-white), which excludes bright-but-coloured pixels such
    as sunlit grass. Clusters smaller than ``min_size`` pixels are ignored
    (OCR noise, specular highlights). Returned largest-first.
    """
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
    mask = rgb.min(axis=2) >= threshold
    labels, count = ndimage.label(mask, structure=_EIGHT_NEIGHBOURS)
    halos: list[Halo] = []
    for label in range(1, count + 1):
        pixels = labels == label
        size = int(pixels.sum())
        if size < min_size:
            continue
        ys, xs = np.nonzero(pixels)
        halos.append(Halo(x=int(xs.mean()), y=int(ys.mean()), size=size))
    halos.sort(key=lambda halo: -halo.size)
    return halos
