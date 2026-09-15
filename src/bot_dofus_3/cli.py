"""Feature 011: CLI smoke-test runner for the Dofus client.

An application tool (not a service) that drives the real :class:`DofusClient`
(feature 008) through a smoke test: move in every cardinal direction, then issue a
handful of random window-relative clicks. It imports the **standard library only**
(``random``, ``time``); it never imports ``pyautogui`` or ``pygetwindow`` — that IO
lives in the services. Run it with::

    uv run python -m bot_dofus_3.cli

Nothing here performs window focus or real input; the injected ``sleep`` bounds the
delay between actions and is swappable for tests.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable

from bot_dofus_3.services.client import DofusClient
from bot_dofus_3.services.farm import FarmRunner, load_farm_config
from bot_dofus_3.services.focus import get_focus_service
from bot_dofus_3.services.logger import Logger
from bot_dofus_3.services.movement import Direction
from bot_dofus_3.services.window import Window, find_dofus_window

__all__ = ["TestRunner", "main"]

#: Seconds to wait between actions (hardcoded for now — change this constant).
TIMEOUT = 10.0

#: Random window-relative clicks to issue per run.
RANDOM_CLICKS = 5

#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


class TestRunner:
    """Drive a DofusClient through a smoke test: move each direction, then random clicks.

    Everything that touches the outside world is injectable for testing:
    client (the DofusClient), window_finder (to get window bounds for random clicks),
    sleep (the inter-action delay), rng (random source), directions, timeout.
    """

    def __init__(
        self,
        client: DofusClient,
        window_finder: Callable[[], Window] = find_dofus_window,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random = _DEFAULT_RNG,
        directions: list[Direction] | None = None,
        timeout: float = TIMEOUT,
    ) -> None:
        self._client = client
        self._window_finder = window_finder
        self._sleep = sleep
        self._rng = rng
        self._directions = list(directions) if directions is not None else list(Direction)
        self._timeout = timeout

    def _random_point(self) -> tuple[int, int]:
        window = self._window_finder()
        x = self._rng.randint(0, window.width - 1)
        y = self._rng.randint(0, window.height - 1)
        return x, y

    def run(self) -> dict[str, int]:
        """Move in each direction, delay between actions, then click randomly.

        Returns a summary ``{"moves": <n>, "clicks": <RANDOM_CLICKS>}``.
        """
        # Move in each direction, delay between actions.
        for direction in self._directions:
            self._client.move(direction)
            self._sleep(self._timeout)
        # Random clicks within the window, delay between actions.
        for _ in range(RANDOM_CLICKS):
            x, y = self._random_point()
            self._client.click(x, y)
            self._sleep(self._timeout)
        return {"moves": len(self._directions), "clicks": RANDOM_CLICKS}


def main(config_path: str = "examples/farm_example.json") -> None:
    """Focus Dofus, print instructions, then run the farming loop."""
    logger = Logger()
    client = DofusClient(logger=logger)
    focus_service = get_focus_service()
    focus_service.focus()
    print(
        "=== Farm loop ===\n"
        "1. In Dofus use /travel to the first map start position.\n"
        "2. Play the first map manually to collect.\n"
        "3. Return to this terminal and press Enter to let the bot run the loop.\n"
    )
    config = load_farm_config(config_path)
    FarmRunner(client=client, config=config, logger=logger, focus=focus_service.focus).run()


if __name__ == "__main__":
    main()
