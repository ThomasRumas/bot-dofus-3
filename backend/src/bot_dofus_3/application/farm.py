"""Feature 013/014: farming loop (config + runner).

Start Dofus X/Y + ordered {map, direction} path + occurrence count. Between moves, a
random delay (default 1-10s). Enter handoff via terminal input() (no external deps).
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from bot_dofus_3.application.ports import LoggerLike, MoveClient
from bot_dofus_3.domain.movement import Direction

__all__ = ["FarmConfig", "FarmMap", "FarmRunner", "FarmStep", "load_farm_config"]


@dataclass(frozen=True)
class FarmMap:
    """A Dofus map coordinate (x, y)."""

    x: int
    y: int


@dataclass(frozen=True)
class FarmStep:
    """Move in a direction to reach the map at (x, y)."""

    map: FarmMap
    direction: Direction


@dataclass(frozen=True)
class FarmConfig:
    """A farming loop definition."""

    name: str
    start: FarmMap
    path: list[FarmStep]
    occurrences: int
    delay_seconds: tuple[int, int] = (1, 10)


def load_farm_config(path: str | Path) -> FarmConfig:
    """Load a FarmConfig from a JSON file matching the documented shape."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("farm config must be a JSON object")

    name = data.get("name", "Farm loop")
    if "name" in data and not isinstance(name, str):
        raise ValueError("farm config 'name' must be a string")

    start_data = data.get("start")
    if (
        not isinstance(start_data, dict)
        or "map" not in start_data
        or not isinstance(start_data["map"], dict)
    ):
        raise ValueError("farm config 'start' must be {map: {x, y}}")
    start_map = start_data["map"]
    if "x" not in start_map or "y" not in start_map:
        raise ValueError("farm config 'start.map' must have x and y")
    try:
        start = FarmMap(x=int(start_map["x"]), y=int(start_map["y"]))
    except (TypeError, ValueError) as exc:
        raise ValueError("farm config 'start.map' x and y must be numeric") from exc

    path_data = data.get("path")
    if not isinstance(path_data, list) or not path_data:
        raise ValueError("farm config 'path' must be a non-empty list of {map, direction}")
    steps: list[FarmStep] = []
    for i, step in enumerate(path_data):
        if (
            not isinstance(step, dict)
            or not isinstance(step.get("map"), dict)
            or "direction" not in step
        ):
            raise ValueError(
                f"farm config path[{i}] must be a step with map {{x, y}} and direction"
            )
        step_map = step["map"]
        if "x" not in step_map or "y" not in step_map:
            raise ValueError(f"farm config path[{i}].map must have x and y")
        direction_raw = step["direction"]
        if not isinstance(direction_raw, str):
            raise ValueError(f"farm config path[{i}] direction must be a string")
        try:
            direction = Direction(direction_raw.lower())
        except ValueError as exc:
            raise ValueError(
                f"farm config path[{i}] direction {direction_raw!r} is not one of "
                f"{[d.name.lower() for d in Direction]}"
            ) from exc
        try:
            coords = FarmMap(x=int(step_map["x"]), y=int(step_map["y"]))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"farm config path[{i}].map x and y must be numeric") from exc
        steps.append(FarmStep(map=coords, direction=direction))

    occurrences = data.get("occurrences", 1)
    if not isinstance(occurrences, int) or occurrences < 1:
        raise ValueError("farm config 'occurrences' must be an integer >= 1")
    delay = data.get("delay_seconds", (1, 10))
    if (
        not isinstance(delay, (list, tuple))
        or len(delay) != 2
        or not all(isinstance(d, int) for d in delay)
        or delay[0] > delay[1]
    ):
        raise ValueError("farm config 'delay_seconds' must be [min, max] integers with min <= max")

    return FarmConfig(
        name=name,
        start=start,
        path=steps,
        occurrences=occurrences,
        delay_seconds=(delay[0], delay[1]),
    )


#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


class FarmRunner:
    """Execute a FarmConfig against a DofusClient.

    All side effects are injectable for tests: client (DofusClient), sleep, rng,
    logger (optional), wait_for_start (default input() — terminal Enter handoff), and
    focus (called before each occurrence to restore Dofus keyboard focus after the
    terminal handoff; optional).
    """

    def __init__(
        self,
        client: MoveClient,
        config: FarmConfig,
        *,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random = _DEFAULT_RNG,
        logger: LoggerLike | None = None,
        wait_for_start: Callable[[str], str] = input,
        focus: Callable[[], None] | None = None,
    ) -> None:
        self._client = client
        self._config = config
        self._sleep = sleep
        self._rng = rng
        self._logger = logger
        self._wait_for_start = wait_for_start
        self._focus = focus

    def _log(self, message: str) -> None:
        if self._logger is not None:
            self._logger.log(message)

    def run(self) -> dict[str, int]:
        """Wait for the operator (Enter), then run the path `occurrences` times.

        Re-focuses Dofus before each occurrence (when a focus callable is provided),
        since the terminal Enter handoff steals keyboard focus. Returns
        {"occurrences": <n>, "moves": <n>}.
        """
        config = self._config
        self._log(
            f"Farm loop {config.name} starting at dofus map x={config.start.x}, y={config.start.y}"
        )
        self._wait_for_start(
            "Play the first map manually, then press Enter to let the bot run the loop..."
        )
        moves = 0
        for iteration in range(1, config.occurrences + 1):
            if self._focus is not None:
                self._focus()
            self._log(f"Start of loop iteration {iteration}")
            for step in config.path:
                self._client.move(step.direction)
                moves += 1
                delay = self._rng.randint(*config.delay_seconds)
                self._sleep(delay)
        self._log(
            f"Farm loop {config.name} complete: {config.occurrences} occurrence(s), {moves} move(s)"
        )
        return {"occurrences": config.occurrences, "moves": moves}
