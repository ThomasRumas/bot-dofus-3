"""Bot run control: the single harvest run the bot-control API drives.

The API runs the harvest off its event loop: one run at a time (the physical
client cannot do two), a cooperative stop the runner observes at its next
checkpoint, and a run state the frontend polls. The runner factory — the only
callable that knows the desktop concretes — is injected by ``bootstrap.py``;
tests inject a factory over fakes. ``HarvestRunControl`` lives here rather than
in ``ports.py`` because ``harvest.py`` imports ``ports.py``: defining the port
there would close an import cycle.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.domain.errors import NoActiveRun, RunAlreadyActive

__all__ = ["HarvestRunControl", "HarvestRunController", "RunInfo", "RunState"]

RunState = Literal["idle", "running", "stopping", "stopped", "completed", "error"]


@dataclass(frozen=True)
class RunInfo:
    """Snapshot of the single harvest run the bot-control API exposes."""

    state: RunState
    map_x: int | None
    map_y: int | None
    result: dict[str, int] | None
    error: str | None


class HarvestRunControl(Protocol):
    """The bot-control surface the HTTP API exposes for the single harvest run."""

    def start(self, map_x: int, map_y: int, item_ids: list[int] | None = None) -> RunInfo: ...

    def status(self) -> RunInfo: ...

    def stop(self) -> RunInfo: ...


class HarvestRunController:
    """Start/monitor/stop the one harvest run; thread-safe, one run at a time."""

    def __init__(
        self,
        *,
        db_path: str,
        runner_factory: Callable[[HarvestConfig, Callable[[], bool]], HarvestRunner],
    ) -> None:
        self._db_path = db_path
        self._runner_factory = runner_factory
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._info = RunInfo(state="idle", map_x=None, map_y=None, result=None, error=None)

    def start(self, map_x: int, map_y: int, item_ids: list[int] | None = None) -> RunInfo:
        """Begin a harvest run in a background worker; reject while one is active.

        ``item_ids`` restricts the sweep to the selected resources (intersection
        with the map's); None sweeps every resource the database lists.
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
            worker = threading.Thread(target=self._execute, args=(config,), daemon=True)
            worker.start()
            # Return the start snapshot: the worker may already have finished by now.
            return info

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

    def _execute(self, config: HarvestConfig) -> None:
        """Worker body: build the runner, run it, record the outcome. Never raises."""
        try:
            runner = self._runner_factory(config, self._stop.is_set)
            result = runner.run()
        except Exception as exc:
            # Not a bare swallow: the failure becomes the run state the API surfaces.
            with self._lock:
                self._info = RunInfo(
                    state="error",
                    map_x=config.map_x,
                    map_y=config.map_y,
                    result=None,
                    error=str(exc),
                )
            return
        with self._lock:
            state: RunState = "stopped" if self._stop.is_set() else "completed"
            self._info = RunInfo(
                state=state,
                map_x=config.map_x,
                map_y=config.map_y,
                result=result,
                error=None,
            )
