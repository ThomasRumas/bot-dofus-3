"""Tests for tooltip OCR: box isolation, normalisation, depletion detection."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from bot_dofus_3.domain.tooltip import is_depleted, normalize_name
from bot_dofus_3.infrastructure.ocr import (
    find_tooltip_box,
    ocr_tooltip,
)

# DejaVu Sans ships with the tests (license: fixtures/LICENSE-DejaVu.txt): the
# synthetic tooltips must render identically on every OS, and Apple system fonts
# are not redistributable.
_FONT_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "DejaVuSans.ttf"


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_FONT_FILE, size)


def _tooltip_image() -> Image.Image:
    """Busy wheat-like background with a dark tooltip box carrying white text."""
    img = Image.new("RGB", (300, 170), (150, 130, 70))
    draw = ImageDraw.Draw(img)
    for x in range(0, 300, 12):  # bright wheat-stalk texture (never dark)
        draw.line([(x, 0), (x + 6, 170)], fill=(185, 165, 95))
    draw.rectangle([100, 50, 200, 120], fill=(30, 35, 60))  # dark tooltip box
    draw.text((110, 58), "Blé", fill=(255, 255, 255), font=_font(22))
    draw.text((110, 90), "Faucher", fill=(255, 255, 255), font=_font(16))
    return img


def test_normalize_strips_case_accents_and_whitespace() -> None:
    assert normalize_name("Blé") == "ble"
    assert normalize_name("Trèfle à 5 feuilles") == "trefle a 5 feuilles"
    assert normalize_name("  EPUISÉ  ") == "epuise"
    assert normalize_name("Greuvette") == "greuvette"


def test_normalize_handles_empty_and_punctuation() -> None:
    assert normalize_name("") == ""
    assert normalize_name("  ") == ""


def test_is_depleted_matches_epuise() -> None:
    assert is_depleted("epuise") is True
    assert is_depleted("orge epuise +0 xp") is True


def test_is_depleted_false_for_available() -> None:
    assert is_depleted("ble faucher") is False
    assert is_depleted("trefle a 5 feuilles faucher") is False
    assert is_depleted("") is False


def test_find_tooltip_box_isolates_dark_box() -> None:
    box = find_tooltip_box(_tooltip_image())
    assert box is not None
    x0, y0, x1, y1 = box
    # the box must surround the drawn tooltip rectangle [100, 50, 200, 120]
    assert x0 <= 100 and y0 <= 50 and x1 >= 200 and y1 >= 120


def test_find_tooltip_box_prefers_box_with_most_text() -> None:
    img = Image.new("RGB", (300, 170), (150, 130, 70))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 60, 60], fill=(30, 35, 60))  # small dark decoy
    draw.rectangle([120, 60, 240, 140], fill=(30, 35, 60))  # the real tooltip
    draw.text((130, 75), "Orge", fill=(255, 255, 255), font=_font(24))
    box = find_tooltip_box(img)
    assert box is not None
    assert box[0] >= 120  # picked the text-heavy box, not the decoy


def test_find_tooltip_box_none_without_tooltip() -> None:
    plain = Image.new("RGB", (300, 170), (150, 130, 70))
    assert find_tooltip_box(plain) is None


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract binary not installed")
def test_ocr_tooltip_reads_synthetic_tooltip() -> None:
    text = normalize_name(ocr_tooltip(_tooltip_image()))
    assert "ble" in text
    assert "faucher" in text


def _window_with_quest_tracker_and_tooltip() -> Image.Image:
    """Green game area + a text-heavy quest panel (far left) + a tooltip near (600, 400)."""
    img = Image.new("RGB", (1200, 800), (90, 140, 60))
    draw = ImageDraw.Draw(img)
    font = _font(14)
    draw.rectangle([10, 60, 220, 320], fill=(25, 30, 50))  # quest tracker: many lines
    for i, line in enumerate(["Collection", "des Texts", "Retourner", "aux Metas", "Malediction", "Frigost"]):
        draw.text((20, 75 + i * 22), line, fill=(255, 255, 255), font=font)
    draw.rectangle([640, 360, 760, 440], fill=(25, 30, 50))  # the harvest tooltip
    draw.text((655, 372), "Blé", fill=(255, 255, 255), font=font)
    draw.text((655, 405), "Faucher", fill=(255, 255, 255), font=font)
    return img


def test_find_tooltip_box_most_text_picks_quest_tracker() -> None:
    # Without a hover point, the text-heavy quest panel wins (wrong for harvesting).
    assert find_tooltip_box(_window_with_quest_tracker_and_tooltip()) == (10, 60, 220, 320)


def test_find_tooltip_box_near_picks_tooltip_over_quest_tracker() -> None:
    # With the hover point, the tooltip (closest to the cursor) wins.
    box = find_tooltip_box(_window_with_quest_tracker_and_tooltip(), near=(600, 400))
    assert box == (640, 360, 760, 440)
