"""Tests for feature 008: Dofus client (DofusClient click + move)."""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import MagicMock, patch

import pytest

from bot_dofus_3.domain.movement import Direction, Map
from bot_dofus_3.domain.window import Window
from bot_dofus_3.infrastructure import client
from bot_dofus_3.infrastructure.client import DofusClient
from bot_dofus_3.infrastructure.window import DofusWindowNotFound


def fake_finder(
    window: Window,
    *,
    raises: Exception | None = None,
    record: list[str] | None = None,
) -> Callable[[str], Window]:
    """Build a window finder that returns ``window`` or raises ``raises``.

    When ``record`` is given, the finder appends its ``title_contains`` argument so a
    test can assert which title filter was forwarded.
    """
    recorded: list[str] = record if record is not None else []

    def _finder(title_contains: str) -> Window:
        recorded.append(title_contains)
        if raises is not None:
            raise raises
        return window

    return _finder


def test_click_converts_and_clicks_absolute():
    # AC-1: click converts window-relative -> absolute, presses with a ~50 ms hold,
    # and returns the absolute ints.
    window = Window("Dofus - Release", left=120, top=60, width=640, height=480)
    with patch.object(client, "pyautogui") as pyautogui:
        result = DofusClient(window_finder=fake_finder(window)).click(10, 20)
    assert result == (130, 80)
    pyautogui.mouseDown.assert_called_once_with(130, 80, button="left")
    pyautogui.sleep.assert_called_once_with(0.05)
    pyautogui.mouseUp.assert_called_once_with(130, 80, button="left")


def test_click_propagates_window_not_found():
    # AC-2: a finder that cannot locate the window lets DofusWindowNotFound propagate.
    finder = fake_finder(Window("t", 0, 0, 1, 1), raises=DofusWindowNotFound("no window"))
    with patch.object(client, "pyautogui"), pytest.raises(DofusWindowNotFound):
        DofusClient(window_finder=finder).click(0, 0)


def test_click_forwards_title_contains():
    # AC-2: click forwards its configured title_contains to the finder.
    record: list[str] = []
    window = Window("t", 0, 0, 1, 1)
    with patch.object(client, "pyautogui"):
        DofusClient(
            window_finder=fake_finder(window, record=record), title_contains="Dofus 3"
        ).click(1, 1)
    assert record == ["Dofus 3"]


def test_default_movements_and_title_contains():
    # AC-4: no-args ctor builds a fresh Map (default bindings) and defaults
    # title_contains to "Dofus".
    record: list[str] = []
    with patch.object(client, "pyautogui"):
        c = DofusClient(window_finder=fake_finder(Window("t", 0, 0, 1, 1), record=record))
        assert c.click(0, 0) == (0, 0)
        assert record == ["Dofus"]
    assert c._movements.keys_for(Direction.NORTH) == ("Alt", "Up")


def test_click_returns_window_absolute_coords():
    # EC-1: click delegates conversion to the window and returns its (int) absolute
    # coords verbatim; float->int truncation lives in Window.to_screen (feature 007).
    window = Window("t", left=1, top=2, width=1, height=1)
    with patch.object(client, "pyautogui") as pyautogui:
        result = DofusClient(window_finder=fake_finder(window)).click(3, 4)
    assert result == window.to_screen(3, 4) == (4, 6)
    assert isinstance(result[0], int) and isinstance(result[1], int)
    pyautogui.mouseDown.assert_called_once_with(4, 6, button="left")
    pyautogui.sleep.assert_called_once_with(0.05)
    pyautogui.mouseUp.assert_called_once_with(4, 6, button="left")


def test_move_sends_ordered_default_combo():
    # AC-3: move resolves the direction to its ordered combo and sends it via hotkey
    # (modifier first).
    with patch.object(client, "pyautogui") as pyautogui:
        DofusClient().move(Direction.NORTH)
    pyautogui.hotkey.assert_called_once_with("Alt", "Up")


def test_move_sends_custom_rebinding_combo():
    # EC-2: a user rebinding is sent verbatim (order + length preserved).
    m = Map()
    m.override(Direction.NORTH, ["W"])
    with patch.object(client, "pyautogui") as pyautogui:
        DofusClient(movements=m).move(Direction.NORTH)
    pyautogui.hotkey.assert_called_once_with("W")


def test_move_missing_direction_raises_key_error():
    # EC-3: a direction absent from the Map raises KeyError, propagating out of move.
    m = Map()
    m.remove(Direction.SOUTH)
    with patch.object(client, "pyautogui"), pytest.raises(KeyError):
        DofusClient(movements=m).move(Direction.SOUTH)


def test_click_defaults_title_contains_to_dofus():
    # EC-4: with no title arg, click forwards "Dofus" to the finder.
    record: list[str] = []
    with patch.object(client, "pyautogui"):
        DofusClient(window_finder=fake_finder(Window("t", 0, 0, 1, 1), record=record)).click(0, 0)
    assert record == ["Dofus"]


def test_move_does_not_touch_window_finder():
    # AC-4: move performs no auto-focus; it never calls the window finder.
    finder = fake_finder(Window("t", 0, 0, 1, 1))
    with patch.object(client, "pyautogui") as pyautogui:
        DofusClient(window_finder=finder).move(Direction.EAST)
    pyautogui.hotkey.assert_called_once_with("Alt", "Right")


def test_click_logs_action_when_logger_injected():
    # AC-3: an injected logger records the click with window-relative + absolute coords.
    window = Window("Dofus - Release", left=120, top=60, width=640, height=480)
    spy = MagicMock()
    with patch.object(client, "pyautogui"):
        DofusClient(window_finder=fake_finder(window), logger=spy).click(10, 20)
    spy.log.assert_called_once_with("CLICK window=(10,20) screen=(130,80)")


def test_move_logs_action_when_logger_injected():
    # AC-4: an injected logger records the move as "<DIR> -> <combo>".
    spy = MagicMock()
    with patch.object(client, "pyautogui"):
        DofusClient(logger=spy).move(Direction.NORTH)
    spy.log.assert_called_once_with("MOVE NORTH -> Alt,Up")


def test_no_logger_means_no_logging_and_unchanged_behavior():
    # AC-5: with no logger injected, _logger is None and IO behaves exactly as before.
    window = Window("t", 0, 0, 1, 1)
    with patch.object(client, "pyautogui") as pyautogui:
        c = DofusClient(window_finder=fake_finder(window))
        assert c._logger is None
        assert c.click(3, 4) == (3, 4)
    pyautogui.mouseDown.assert_called_once_with(3, 4, button="left")
    pyautogui.sleep.assert_called_once_with(0.05)
    pyautogui.mouseUp.assert_called_once_with(3, 4, button="left")

    with patch.object(client, "pyautogui") as pyautogui:
        DofusClient().move(Direction.SOUTH)
    pyautogui.hotkey.assert_called_once_with("Alt", "Down")
