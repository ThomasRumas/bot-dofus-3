"""OCR the harvest tooltip and normalise resource names for matching.

The tooltip is white text on a dark box, usually over a busy game background
(wheat fields, foliage). Tesseract's auto-segmentation fails on that textured
background, so :func:`ocr_tooltip` first isolates the dark tooltip box (the
connected dark region holding the most white text pixels), then inverts and
upscales it and OCRs just the box. Names are normalised (lower-case, accents
stripped, whitespace collapsed) so OCR noise and the game's accent French
(Blé, Trèfle à 5 feuilles…) match database names robustly.
"""

from __future__ import annotations

import unicodedata

import numpy as np
import pytesseract
from PIL import Image, ImageOps
from scipy import ndimage

__all__ = [
    "DEPLETED_TOKEN",
    "find_tooltip_box",
    "is_depleted",
    "normalize_name",
    "ocr_tooltip",
]

#: Normalised marker for a depleted ("Epuisé") node.
DEPLETED_TOKEN = "epuise"

#: 8-connectivity so the dark box stays in one component.
_EIGHT = np.ones((3, 3), dtype=int)


def find_tooltip_box(
    image: Image.Image,
    dark_threshold: int = 90,
    min_area: int = 400,
    min_white: int = 40,
    near: tuple[int, int] | None = None,
) -> tuple[int, int, int, int] | None:
    """Return the dark tooltip box ``(x0, y0, x1, y1)``, or ``None``.

    A tooltip is a dark box carrying white text. Connected dark regions big
    enough (``min_area``) and holding enough white text pixels (``min_white``)
    are candidates.

    With ``near=(x, y)`` the candidate whose centre is closest to that point is
    returned — the tooltip appears where you hover, so this skips far-away UI
    panels (quest tracker, chat) that carry more text than the tooltip. Without
    ``near``, the candidate with the most white pixels is returned.
    """
    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    dark = arr.max(axis=2) < dark_threshold
    labels, count = ndimage.label(dark, structure=_EIGHT)
    # Component sizes and bounding boxes in single passes. The previous
    # ``np.nonzero(labels == label)`` rescanned the whole frame per component
    # (O(components x pixels), ~8s on a busy game frame with ~2000 dark regions).
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    boxes = ndimage.find_objects(labels)  # boxes[label - 1]
    candidates: list[tuple[int, int, int, int, int]] = []
    for label in np.nonzero(sizes[1:] >= min_area)[0] + 1:
        sy, sx = boxes[label - 1]
        region = arr[sy, sx]
        white = int((region.max(axis=2) > 200).sum())
        if white >= min_white:
            candidates.append((sx.start, sy.start, sx.stop - 1, sy.stop - 1, white))
    if not candidates:
        return None
    if near is not None:
        nx, ny = near
        chosen = min(
            candidates,
            key=lambda c: ((c[0] + c[2]) / 2 - nx) ** 2 + ((c[1] + c[3]) / 2 - ny) ** 2,
        )
    else:
        chosen = max(candidates, key=lambda c: c[4])
    return chosen[:4]


def ocr_tooltip(
    image: Image.Image, lang: str = "fra", near: tuple[int, int] | None = None
) -> str:
    """Isolate the tooltip box, invert + upscale it, and OCR the box.

    ``near`` is the hover point: the tooltip is the text box closest to it, so
    distant UI panels are not mistaken for it. Returns ``""`` when no tooltip
    box is found (nothing to hover, or the modal is not on screen).

    The fringe around the dark box is trimmed and the upscale is NEAREST:
    LANCZOS blurs the small button line ("Faucher" / "Epuisé") enough for
    Tesseract to hallucinate it, which made depleted nodes look available.
    """
    box = find_tooltip_box(image, near=near)
    if box is None:
        return ""
    x0, y0, x1, y1 = box
    crop = image.crop((max(0, x0 - 4), max(0, y0 - 4), x1 + 5, y1 + 5))
    inverted = ImageOps.invert(crop.convert("RGB"))
    w, h = inverted.size
    tight = inverted.crop((3, 3, w - 3, h - 3)) if w > 6 and h > 6 else inverted
    enlarged = tight.resize((tight.width * 4, tight.height * 4), Image.Resampling.NEAREST)
    return pytesseract.image_to_string(enlarged, lang=lang, config="--psm 6 --oem 1")


def normalize_name(text: str) -> str:
    """Lower-case, strip accents (NFD + drop marks), collapse whitespace."""
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


def is_depleted(normalized_text: str) -> bool:
    """True when the normalised tooltip marks the node as depleted ("Epuisé")."""
    return DEPLETED_TOKEN in normalized_text
