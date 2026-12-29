"""Feature 016: autonomous path run — multi-map harvest + map transitions.

The orchestrator the bot-control API runs for a PATH launch: ONE pass over an
ordered path, harvesting the selected resources on each map (composed from
:class:`~bot_dofus_3.application.harvest.HarvestRunner` per map — sweep, tooltip
OCR, combat pause and the cooperative stop are the harvest runner's, never
duplicated here), then — unless the map was the last — one cardinal hotkey +
a random delay toward the next map (the ``examples/farm_example.json``
mechanics: :meth:`MoveClient.move` + ``rng.randint`` + ``sleep``).

The launch contract (Q6a): the request asserts the character is already on the
path's first map — the runner does not detect its position.

shortcut: blind replay — each transition is one cardinal hotkey + delay with no
map-arrival detection; a desynced client (e.g. a diagonal scroll-only edge from
path generation) is not detected. Arrival detection is out of scope.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.application.ports import LoggerLike, MoveClient
from bot_dofus_3.domain.errors import InvalidPathStep
from bot_dofus_3.domain.movement import Direction

__all__ = ["PathRunConfig", "PathRunStep", "PathRunner"]

#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


@dataclass(frozen=True)
class PathRunStep:
    """One map visit: where to harvest, and the move that reaches the NEXT map.

    ``direction`` is ``None`` on the last step only (the 015 route convention);
    the runner replays exactly this cardinal direction (blind replay). The
    per-map ``item_ids`` come from Dofus Maps; None means unknown (hand-crafted
    steps), while an empty list explicitly marks a transition without a selected
    resource. The launch's global selection controls which resources are harvested.
    """

    map_id: int
    pos_x: int
    pos_y: int
    direction: Direction | None
    #: The world the step's map belongs to: it narrows the harvest database
    #: lookups when several worlds share the step's coordinates (the 019
    #: discovery pass). None falls back to the unfiltered lookup.
    world_map: int | None = None
    #: Selected resources known by Dofus Maps on this map; None means unknown.
    item_ids: list[int] | None = None


@dataclass(frozen=True)
class PathRunConfig:
    """One autonomous path run: the ordered steps + the global resource selection."""

    steps: list[PathRunStep]
    db_path: str
    #: When set, every map sweeps only these resources (intersection with the
    #: map's, HarvestRunner's job); None sweeps every resource the DB lists.
    item_ids: list[int] | None = None
    #: Inter-map transition delay bounds, in seconds (farm_example.json's range).
    delay_seconds: tuple[int, int] = (3, 10)


class PathRunner:
    """Run one autonomous pass over a path; every side effect is injectable.

    Per map: build a ``HarvestRunner`` through the harvest factory (the same
    seam the run controller injects — the desktop wiring stays in
    ``bootstrap.py``), run it, aggregate the totals. Between maps (never after
    the last): ``move_client.move`` with the step's direction, then a random
    delay. The cooperative stop is checked between cells (the harvest runner's
    checkpoints, fed the same signal) and between maps (before each map's
    harvest, and after the harvest before any move).
    """

    def __init__(
        self,
        *,
        config: PathRunConfig,
        move_client: MoveClient,
        harvest_factory: Callable[[HarvestConfig, Callable[[], bool]], HarvestRunner],
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random = _DEFAULT_RNG,
        logger: LoggerLike | None = None,
        # Cooperative stop (the API run controller injects it); None never stops.
        should_stop: Callable[[], bool] | None = None,
        # Called at the start of each map with its 0-based index; the run
        # controller reports the current map's progress from it.
        on_progress: Callable[[int, PathRunStep], None] | None = None,
    ) -> None:
        self._config = config
        self._client = move_client
        self._harvest_factory = harvest_factory
        self._sleep = sleep
        self._rng = rng
        self._logger = logger
        self._should_stop = should_stop
        self._on_progress = on_progress

    def _log(self, message: str) -> None:
        if self._logger is not None:
            self._logger.log(message)

    def _stop_requested(self) -> bool:
        """Cooperative stop signal (injected by the API run controller); None never stops."""
        return self._should_stop is not None and self._should_stop()

    def run(self) -> dict[str, int]:
        """One autonomous pass over the path; aggregate ``{available, harvested, rounds}``.

        Runs the harvest runner's discovery pass on maps known to hold a selected
        resource. With a global selection, a step whose per-step ``item_ids`` has
        no intersection is a transition: it is not scanned and the runner moves
        directly to the next map. Movement uses one cardinal hotkey + a random
        delay. A stop request ends the pass at its next checkpoint with partial totals.
        """
        config = self._config
        # The harvest factory takes a non-optional stop callable; None never stops.
        stop = self._should_stop if self._should_stop is not None else (lambda: False)
        selected = set(config.item_ids) if config.item_ids is not None else None
        available = harvested = rounds = 0
        steps = config.steps
        for index, step in enumerate(steps):
            if self._stop_requested():
                self._log("Stop requested; ending path run")
                break
            if self._on_progress is not None:
                self._on_progress(index, step)
            if (
                selected is not None
                and step.item_ids is not None
                and not selected.intersection(step.item_ids)
            ):
                self._log(f"Transition map ({step.pos_x},{step.pos_y}); skipping harvest")
            else:
                self._log(f"Harvest map ({step.pos_x},{step.pos_y}) [{index + 1}/{len(steps)}]")
                result = self._harvest_factory(
                    HarvestConfig(
                        map_x=step.pos_x,
                        map_y=step.pos_y,
                        db_path=config.db_path,
                        item_ids=config.item_ids,
                        world_map=step.world_map,
                    ),
                    stop,
                ).run()
                available += result["available"]
                harvested += result["harvested"]
                rounds += result["rounds"]
            if index == len(steps) - 1:
                self._log("Path complete")
                break
            if self._stop_requested():
                self._log("Stop requested; no further moves")
                break
            if step.direction is None:
                raise InvalidPathStep(f"path step {index} has no movement direction")
            # farm_example mechanics: one directional hotkey, then a random delay.
            # The delay is not interruptible: a stop request takes effect after it,
            # breaking before the next map's harvest.
            self._client.move(step.direction)
            delay = self._rng.randint(*config.delay_seconds)
            self._sleep(delay)
        return {"available": available, "harvested": harvested, "rounds": rounds}
