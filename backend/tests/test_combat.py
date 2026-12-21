"""Tests for combat detection (red / blue positioning cells)."""

from __future__ import annotations

from PIL import Image, ImageDraw

from bot_dofus_3.infrastructure.combat import detect_combat


def _combat_image() -> Image.Image:
    img = Image.new("RGB", (400, 300), (90, 120, 60))  # grassy map
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 60, 220, 120], fill=(200, 60, 50))    # red enemy cells
    draw.rectangle([180, 160, 340, 220], fill=(60, 110, 200))  # blue player cells
    return img


def test_detects_combat() -> None:
    assert detect_combat(_combat_image()) is True


def test_no_combat_on_plain_map() -> None:
    assert detect_combat(Image.new("RGB", (400, 300), (90, 120, 60))) is False


def test_requires_both_colors() -> None:
    only_red = Image.new("RGB", (400, 300), (90, 120, 60))
    ImageDraw.Draw(only_red).rectangle([60, 60, 220, 120], fill=(200, 60, 50))
    assert detect_combat(only_red) is False  # blue side missing -> not a combat board
