"""CLI smoke-test runner for the Dofus client (feature 011).

An application tool that drives a client through a smoke test: move in every cardinal
direction, then issue a handful of random window-relative clicks. It imports the
**standard library only** (``random``, ``time``); all real IO lives behind the injected
client and window seams. Nothing here performs window focus or real input; the injected
``sleep`` bounds the delay between actions and is swappable for tests.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable

from bot_dofus_3.application.ports import SmokeClient
from bot_dofus_3.domain.movement import Direction
from bot_dofus_3.domain.window import Window

__all__ = ["RANDOM_CLICKS", "TIMEOUT", "TestRunner"]

#: Seconds to wait between actions (hardcoded for now — change this constant).
TIMEOUT = 10.0

#: Random window-relative clicks to issue per run.
RANDOM_CLICKS = 5

#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


class TestRunner:
    """Drive a client through a smoke test: move each direction, then random clicks.

    Everything that touches the outside world is injectable for testing:
    client (the bot client), window_finder (to get window bounds for random clicks),
    sleep (the inter-action delay), rng (random source), directions, timeout.
    """

    def __init__(
        self,
        client: SmokeClient,
        window_finder: Callable[[], Window],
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
