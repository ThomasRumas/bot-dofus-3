"""Tests for white-halo (interactive overlay) detection."""

from __future__ import annotations

from PIL import Image, ImageDraw

from bot_dofus_3.services.halo import detect_halos

GREEN = (40, 90, 40)


def _canvas() -> Image.Image:
    return Image.new("RGB", (400, 300), GREEN)


def test_detects_white_blobs_largest_first() -> None:
    img = _canvas()
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 100, 140, 140], fill=(255, 255, 255))  # 41x41 big
    draw.rectangle([250, 200, 270, 220], fill=(255, 255, 255))  # 21x21 small
    halos = detect_halos(img, threshold=220, min_size=30)
    assert len(halos) == 2
    assert halos[0].size >= halos[1].size
    big = halos[0]
    assert (big.x, big.y) == (120, 120)  # centre of [100..140]
    assert big.size == 41 * 41


def test_ignores_clusters_below_min_size() -> None:
    img = _canvas()
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 14, 14], fill=(255, 255, 255))  # 5x5 = 25 px < 30
    assert detect_halos(img, threshold=220, min_size=30) == []


def test_excludes_bright_but_coloured_pixels() -> None:
    img = _canvas()
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 100, 160, 160], fill=(255, 255, 0))  # yellow: min channel 0
    assert detect_halos(img, threshold=220, min_size=30) == []


def test_no_halos_on_plain_background() -> None:
    assert detect_halos(_canvas(), threshold=220, min_size=30) == []
