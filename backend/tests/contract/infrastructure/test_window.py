"""Tests for feature 007: window discovery + coordinate conversion."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from bot_dofus_3.domain.window import Window
from bot_dofus_3.infrastructure import window
from bot_dofus_3.infrastructure.window import DofusWindowNotFound, find_dofus_window


def test_to_screen_adds_window_origin():
    # AC-2: window-relative (x, y) maps to absolute (left + x, top + y).
    w = Window("Dofus Fortuhoz - Release", left=100, top=50, width=800, height=600)
    assert w.to_screen(10, 20) == (110, 70)
    assert w.to_screen(0, 0) == (100, 50)


def test_to_screen_coerces_floats_to_int():
    # AC-2: non-int coordinates passed to to_screen are coerced to int.
    w = Window("Dofus - Release", left=10, top=20, width=1, height=1)
    assert w.to_screen(1.5, 2.5) == (11, 22)


def test_window_dataclass_fields():
    # AC-1: returned object carries the five expected fields.
    w = Window("t", 1, 2, 3, 4)
    assert (w.title, w.left, w.top, w.width, w.height) == ("t", 1, 2, 3, 4)


def test_find_returns_window_matching_geometry():
    # AC-1: discovery returns a Window whose fields match the reported geometry.
    titles = ["Some App", "Dofus Fortuhoz - Enutrof - 3.6.11.15 - Release"]
    with patch.object(window, "gw") as gw:
        gw.getAllTitles.return_value = titles
        gw.getWindowGeometry.return_value = (12, 34, 1024, 768)
        result = find_dofus_window()
    assert result == Window("Dofus Fortuhoz - Enutrof - 3.6.11.15 - Release", 12, 34, 1024, 768)
    gw.getAllTitles.assert_called_once()
    gw.getWindowGeometry.assert_called_once_with("Dofus Fortuhoz - Enutrof - 3.6.11.15 - Release")


def test_find_prefers_release_marker():
    # AC-3: among several matches, the preferred "- Release" window is chosen.
    titles = [
        "Dofus old - something",
        "Dofus Fortuhoz - Enutrof - 3.6.11.15 - Release",
        "Dofus other window",
    ]
    with patch.object(window, "gw") as gw:
        gw.getAllTitles.return_value = titles
        gw.getWindowGeometry.return_value = (1, 2, 3, 4)
        result = find_dofus_window()
    assert result.title == "Dofus Fortuhoz - Enutrof - 3.6.11.15 - Release"


def test_find_no_candidates_raises_naming_substring():
    # EC-1: no matching title raises DofusWindowNotFound naming the search substring.
    with patch.object(window, "gw") as gw:
        gw.getAllTitles.return_value = ["Calculator", "Notes"]
        with pytest.raises(DofusWindowNotFound) as exc:
            find_dofus_window(title_contains="Dofus")
    assert "Dofus" in str(exc.value)


def test_find_falls_back_to_first_when_no_release_marker():
    # EC-2: matches exist but none has the release marker -> first candidate wins.
    titles = ["Dofus legacy client", "Dofus second client"]
    with patch.object(window, "gw") as gw:
        gw.getAllTitles.return_value = titles
        gw.getWindowGeometry.return_value = (5, 6, 7, 8)
        result = find_dofus_window(release_marker=" - Release")
    assert result.title == "Dofus legacy client"
    assert (result.left, result.top, result.width, result.height) == (5, 6, 7, 8)


def test_find_is_case_insensitive_and_strips_whitespace():
    # EC-3: matching ignores case and leading/trailing whitespace on titles.
    titles = ["   dOfUs - ReLeAsE  "]
    with patch.object(window, "gw") as gw:
        gw.getAllTitles.return_value = titles
        gw.getWindowGeometry.return_value = (9, 10, 11, 12)
        result = find_dofus_window()
    assert result.title == "   dOfUs - ReLeAsE  "


def test_find_coerces_geometry_to_int():
    # EC-4: geometry values are coerced to int on the returned Window.
    titles = ["Dofus - Release"]
    with patch.object(window, "gw") as gw:
        gw.getAllTitles.return_value = titles
        gw.getWindowGeometry.return_value = (1.0, 2.0, 3.5, 4.2)
        result = find_dofus_window()
    assert isinstance(result.left, int)
    assert isinstance(result.top, int)
    assert isinstance(result.width, int)
    assert isinstance(result.height, int)
    assert (result.left, result.top, result.width, result.height) == (1, 2, 3, 4)
