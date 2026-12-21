"""Bot run control: the harvest run the bot-control API drives.

The API runs the harvest off its event loop: one run at a time (the physical
client cannot do two), a cooperative stop the runner observes at its next
checkpoint, and a run state the frontend polls. Two modes share the machinery:
a single-map run (:meth:`HarvestRunController.start`) and an autonomous path
run (:meth:`HarvestRunController.start_path`, feature 016) — the latter
composes one :class:`~bot_dofus_3.application.harvest.HarvestRunner` per map
plus the map transitions. The runner factories — the only callables that know
the desktop concretes — are injected by ``bootstrap.py``; tests inject a
factory over fakes. ``HarvestRunControl`` lives here rather than in
``ports.py`` because ``harvest.py`` imports ``ports.py``: defining the port
there would close an import cycle.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.application.path_run import PathRunConfig, PathRunner, PathRunStep
from bot_dofus_3.domain.errors import NoActiveRun, RunAlreadyActive

__all__ = ["HarvestRunControl", "HarvestRunController", "RunInfo", "RunState"]

RunState = Literal["idle", "running", "stopping", "stopped", "completed", "error"]

#: Builds the path runner of a path run: the run config, the cooperative stop
#: signal and the progress reporter (the controller's snapshot updater).
PathRunnerFactory = Callable[
    [PathRunConfig, Callable[[], bool], Callable[[int, PathRunStep], None]], PathRunner
]


@dataclass(frozen=True)
class RunInfo:
    """Snapshot of the harvest run the bot-control API exposes."""

    state: RunState
    map_x: int | None
    map_y: int | None
    result: dict[str, int] | None
    error: str | None
    #: Path-run progress (feature 016): None in single-map mode. ``map_index``
    #: is 1-based; ``map_x``/``map_y`` track the CURRENT map during a path run.
    map_id: int | None = None
    map_index: int | None = None
    map_count: int | None = None


class HarvestRunControl(Protocol):
    """The bot-control surface the HTTP API exposes for the harvest run."""

    def start(self, map_x: int, map_y: int, item_ids: list[int] | None = None) -> RunInfo: ...

    def start_path(
        self, steps: list[PathRunStep], item_ids: list[int] | None = None
    ) -> RunInfo: ...

    def status(self) -> RunInfo: ...

    def stop(self) -> RunInfo: ...


class HarvestRunController:
    """Start/monitor/stop the one harvest run; thread-safe, one run at a time."""

    def __init__(
        self,
        *,
        db_path: str,
        runner_factory: Callable[[HarvestConfig, Callable[[], bool]], HarvestRunner],
        # Path-mode factory (feature 016); optional so single-map-only wiring
        # and tests stay valid. start_path raises when it is not wired.
        path_runner_factory: PathRunnerFactory | None = None,
    ) -> None:
        self._db_path = db_path
        self._runner_factory = runner_factory
        self._path_runner_factory = path_runner_factory
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._info = RunInfo(state="idle", map_x=None, map_y=None, result=None, error=None)

    def start(self, map_x: int, map_y: int, item_ids: list[int] | None = None) -> RunInfo:
        """Begin a harvest run in a background worker; reject while one is active.

        ``item_ids`` gates the harvest to cells whose discovered resource is
        selected; every interactive cell is still scanned and recorded. None
        harvests every discovered resource.
        """
        with self._lock:
            if self._info.state in ("running", "stopping"):
                raise RunAlreadyActive("a harvest run is already active")
            self._stop.clear()
            config = HarvestConfig(
                map_x=map_x, map_y=map_y, db_path=self._db_path, item_ids=item_ids
            )
            info = RunInfo(state="running", map_x=map_x, map_y=map_y, result=None, error=None)
            self._info = info
            # The worker only takes the lock once it is done, so starting it here is safe.
            worker = threading.Thread(
                target=self._execute,
                args=(lambda: self._runner_factory(config, self._stop.is_set),),
                daemon=True,
            )
            worker.start()
            # Return the start snapshot: the worker may already have finished by now.
            return info

    def start_path(
        self, steps: list[PathRunStep], item_ids: list[int] | None = None
    ) -> RunInfo:
        """Begin an autonomous path run; reject while one run is active.

        The launch asserts the character is already on ``steps[0]`` (Q6a): the
        runner harvests each map in order, then moves toward the next with one
        cardinal hotkey + a random delay. ``item_ids`` gates each map's harvest
        (cells whose discovered resource is selected); None harvests every
        discovered resource.
        """
        # Local so the worker lambda closes over the narrowed (non-None) factory.
        factory = self._path_runner_factory
        if factory is None:
            raise ValueError("no path runner factory is wired")
        with self._lock:
            if self._info.state in ("running", "stopping"):
                raise RunAlreadyActive("a harvest run is already active")
            self._stop.clear()
            config = PathRunConfig(steps=steps, db_path=self._db_path, item_ids=item_ids)
            first = steps[0]
            info = RunInfo(
                state="running",
                map_x=first.pos_x,
                map_y=first.pos_y,
                result=None,
                error=None,
                map_id=first.map_id,
                map_index=1,
                map_count=len(steps),
            )
            self._info = info
            worker = threading.Thread(
                target=self._execute,
                args=(
                    lambda: factory(
                        config, self._stop.is_set, self._report_progress
                    ),
                ),
                daemon=True,
            )
            worker.start()
            # Return the start snapshot: the worker may already have finished by now.
            return info

    def _report_progress(self, index: int, step: PathRunStep) -> None:
        """Path-runner callback: record the map the worker is on (index is 0-based)."""
        with self._lock:
            self._info = replace(
                self._info,
                map_id=step.map_id,
                map_index=index + 1,
                map_x=step.pos_x,
                map_y=step.pos_y,
            )

    def stop(self) -> RunInfo:
        """Request a cooperative stop; the runner ends at its next checkpoint."""
        with self._lock:
            if self._info.state not in ("running", "stopping"):
                raise NoActiveRun("no harvest run is active")
            self._stop.set()
            self._info = replace(self._info, state="stopping")
            return self._info

    def status(self) -> RunInfo:
        """The current run snapshot (consistent under the lock)."""
        with self._lock:
            return self._info

    def _execute(self, build: Callable[[], HarvestRunner | PathRunner]) -> None:
        """Worker body: build the runner, run it, record the outcome. Never raises.

        The outcome ``replace``\\s the current snapshot, so a path run keeps the
        progress it reached (which map it was on) through stop/error states;
        single-map output is unchanged (the snapshot already holds its coords).
        """
        try:
            result = build().run()
        except Exception as exc:
            # Not a bare swallow: the failure becomes the run state the API surfaces.
            with self._lock:
                self._info = replace(self._info, state="error", result=None, error=str(exc))
            return
        with self._lock:
            state: RunState = "stopped" if self._stop.is_set() else "completed"
            self._info = replace(self._info, state=state, result=result, error=None)
