"""Tests for feature 011: CLI smoke-test runner (TestRunner + main).

Uses the **real** :class:`DofusClient` as a proof of concept: only its pyautogui IO
boundary is stubbed (``patch.object`` on the client service module) and a fake window
finder is injected on the client, so no real window or input device is needed. No
hand-rolled fake client.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from unittest.mock import MagicMock, call, patch

from bot_dofus_3 import bootstrap, cli
from bot_dofus_3.application import smoke
from bot_dofus_3.domain.movement import Direction
from bot_dofus_3.domain.window import Window
from bot_dofus_3.infrastructure import client as client_module
from bot_dofus_3.infrastructure.client import DofusClient

WINDOW = Window("Dofus - Release", left=100, top=50, width=640, height=480)


def client_finder(window: Window) -> Callable[[str], Window]:
    """Finder injected on the real DofusClient for ``click`` (no real window)."""

    def _finder(title_contains: str = "Dofus") -> Window:
        return window

    return _finder


def runner_finder(window: Window) -> Callable[[], Window]:
    """No-arg finder given to TestRunner for random-click bounds."""
    return lambda: window


def make_runner(
    window: Window = WINDOW,
    *,
    sleep: Callable[[float], None] | None = None,
    rng: random.Random | None = None,
    directions: list[Direction] | None = None,
) -> smoke.TestRunner:
    """Build a TestRunner over the real DofusClient with IO stubbed at pyautogui."""
    with patch.object(client_module, "pyautogui"):
        dclient = DofusClient(window_finder=client_finder(window))
    return smoke.TestRunner(
        client=dclient,
        window_finder=runner_finder(window),
        sleep=sleep if sleep is not None else (lambda _d: None),
        rng=rng if rng is not None else random.Random(42),
        directions=directions,
    )


def test_run_moves_each_direction_in_order():
    # AC-1: move() is called once per Direction, in NORTH,SOUTH,WEST,EAST order.
    with patch.object(client_module, "pyautogui") as pyautogui:
        make_runner().run()
    assert pyautogui.hotkey.call_args_list == [
        call("Alt", "Up"),
        call("Alt", "Down"),
        call("Alt", "Left"),
        call("Alt", "Right"),
    ]


def test_run_clicks_random_points_inside_window():
    # AC-2: RANDOM_CLICKS clicks, each window-relative point inside the bounds.
    with patch.object(client_module, "pyautogui") as pyautogui:
        make_runner().run()
    assert pyautogui.mouseDown.call_count == smoke.RANDOM_CLICKS
    for screen_call in pyautogui.mouseDown.call_args_list:
        screen_x, screen_y = screen_call.args
        rel_x, rel_y = screen_x - WINDOW.left, screen_y - WINDOW.top
        assert 0 <= rel_x <= WINDOW.width - 1
        assert 0 <= rel_y <= WINDOW.height - 1


def test_run_sleeps_after_every_action_with_timeout():
    # AC-3 + EC-3: sleep(TIMEOUT) after every action; count == moves + clicks.
    sleeps: list[float] = []
    with patch.object(client_module, "pyautogui"):
        make_runner(sleep=sleeps.append).run()
    assert len(sleeps) == len(list(Direction)) + smoke.RANDOM_CLICKS
    assert all(duration == smoke.TIMEOUT for duration in sleeps)


def test_run_returns_move_click_summary():
    # AC-4: run() returns {"moves": <n>, "clicks": <RANDOM_CLICKS>}.
    with patch.object(client_module, "pyautogui"):
        result = make_runner().run()
    assert result == {"moves": len(list(Direction)), "clicks": smoke.RANDOM_CLICKS}


def test_main_wires_logger_client_and_runner():
    # AC-5 + AC-6: main() builds Logger -> DofusClient, focuses Dofus, loads the farm
    # config, then constructs and runs the FarmRunner. Focus happens before the run.
    order: list[str] = []
    with (
        patch.object(bootstrap, "Logger") as logger_cls,
        patch.object(bootstrap, "DofusClient") as client_cls,
        patch.object(bootstrap, "load_farm_config") as load_config,
        patch.object(bootstrap, "FarmRunner") as runner_cls,
        patch.object(bootstrap, "get_focus_service") as focus_factory,
    ):
        logger_cls.return_value = MagicMock()
        client_cls.return_value = MagicMock()
        load_config.return_value = MagicMock()
        runner_cls.return_value = MagicMock()

        focus_factory.side_effect = lambda *a, **k: (
            order.append("get_focus_service") or focus_factory.return_value
        )
        focus_factory.return_value.focus.side_effect = lambda *a, **k: order.append("focus")
        runner_cls.return_value.run.side_effect = lambda *a, **k: order.append("run")

        cli.main()

        logger_cls.assert_called_once_with()
        client_cls.assert_called_once_with(logger=logger_cls.return_value)
        # AC-6: focus precedes the run.
        assert order == ["get_focus_service", "focus", "run"]
        focus_factory.return_value.focus.assert_called_once()
        load_config.assert_called_once_with("examples/farm_example.json")
        # FarmRunner built with the client, the parsed config, the logger, and the
        # per-occurrence focus re-apply.
        runner_cls.assert_called_once_with(
            client=client_cls.return_value,
            config=load_config.return_value,
            logger=logger_cls.return_value,
            focus=focus_factory.return_value.focus,
        )
        runner_cls.return_value.run.assert_called_once()


def test_run_custom_directions_moves_only_those():
    # EC-1: a custom directions list drives only those moves; summary reflects it.
    with patch.object(client_module, "pyautogui") as pyautogui:
        result = make_runner(directions=[Direction.NORTH]).run()
    assert pyautogui.hotkey.call_count == 1
    assert pyautogui.hotkey.call_args == call("Alt", "Up")
    assert result == {"moves": 1, "clicks": smoke.RANDOM_CLICKS}


def test_run_zero_area_window_clicks_only_corner():
    # EC-2: a 1x1 window still yields valid coords; the only point is (0, 0).
    small = Window("Dofus", left=10, top=10, width=1, height=1)
    with patch.object(client_module, "pyautogui") as pyautogui:
        make_runner(window=small).run()
    for screen_call in pyautogui.click.call_args_list:
        screen_x, screen_y = screen_call.args
        assert (screen_x - small.left, screen_y - small.top) == (0, 0)


def test_run_sleep_never_uses_real_time_sleep():
    # EC-3: the delay is the injected sleep only; the module's real time.sleep is not called.
    sleeps: list[float] = []
    with (
        patch.object(client_module, "pyautogui"),
        patch.object(smoke.time, "sleep") as real_sleep,
    ):
        make_runner(sleep=sleeps.append).run()
    real_sleep.assert_not_called()
    assert len(sleeps) == len(list(Direction)) + smoke.RANDOM_CLICKS
