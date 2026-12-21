"""Composition root: the only module that knows the concrete implementations.

Reads settings in one pass (``StudioConfig`` from CLI arguments and defaults),
instantiates the infrastructure adapters, wires the ports into the app and runs
the CLI flows. The startup schema setup happens once here, before app creation.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.application.path_run import PathRunConfig, PathRunner, PathRunStep
from bot_dofus_3.application.runs import HarvestRunController
from bot_dofus_3.domain.grid import DofusGridMapper, ViewportConfig
from bot_dofus_3.infrastructure.capture import capture_window
from bot_dofus_3.infrastructure.client import DofusClient
from bot_dofus_3.infrastructure.combat import detect_combat
from bot_dofus_3.infrastructure.dofus_maps import DofusMapsLoader
from bot_dofus_3.infrastructure.focus import get_focus_service
from bot_dofus_3.infrastructure.gfx_resolution import ensure_manual_schema, ensure_schema
from bot_dofus_3.infrastructure.logger import Logger
from bot_dofus_3.infrastructure.map_resources import ResourceDatabase
from bot_dofus_3.infrastructure.ocr import find_tooltip_box, ocr_tooltip
from bot_dofus_3.infrastructure.studio_store import SqliteStudioStore
from bot_dofus_3.infrastructure.window import find_dofus_window
from bot_dofus_3.presentation.http.app import create_app

__all__ = [
    "StudioConfig",
    "build_studio_app",
    "serve_studio",
]

DATA = Path("data")


@dataclass(frozen=True)
class StudioConfig:
    """Studio settings: where the data and the built frontend live. All paths overridable from the CLI."""

    db_path: Path = DATA / "map_resources.sqlite"
    cache_dir: Path = DATA / "assets" / "cache"
    dofus_maps: Path = DATA / "dofus_maps_harvest.json"
    dofus_resources: Path = DATA / "dofus_maps_resources.json"
    dofus_worldmaps: Path = DATA / "dofus_maps_worldmaps.json"
    dofus_tiles: Path = DATA / "dofus_maps_tiles.json"
    studio_dist: Path = Path("frontend/dist")

    @property
    def maps_path(self) -> Path | None:
        return self.dofus_maps if self.dofus_maps.exists() else None


def build_studio_app(cfg: StudioConfig) -> FastAPI:
    """Set the database schema up once, wire the ports, and build the studio app."""
    ensure_schema(cfg.db_path)
    ensure_manual_schema(cfg.db_path)
    store = SqliteStudioStore(
        db_path=cfg.db_path,
        maps_path=cfg.maps_path,
        resources_path=cfg.dofus_resources,
    )
    maps = DofusMapsLoader(
        dofus_resources=cfg.dofus_resources,
        dofus_maps=cfg.dofus_maps,
        dofus_worldmaps=cfg.dofus_worldmaps,
        dofus_tiles=cfg.dofus_tiles,
    )
    runs = HarvestRunController(
        db_path=str(cfg.db_path),
        runner_factory=build_harvest_runner,
        path_runner_factory=build_path_runner,
    )
    return create_app(store, maps, cfg.db_path.parent / "maps", runs, cfg.studio_dist)


def serve_studio() -> None:
    """``python -m bot_dofus_3.studio``: serve the studio on localhost."""
    parser = argparse.ArgumentParser(description="Dofus GFX Mapping Administration Studio")
    parser.add_argument("--db", default="data/map_resources.sqlite")
    parser.add_argument("--dofus-maps", default="data/dofus_maps_harvest.json")
    parser.add_argument("--dofus-resources", default="data/dofus_maps_resources.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--studio-dist", default="frontend/dist")
    args = parser.parse_args()

    cfg = StudioConfig(
        db_path=Path(args.db),
        dofus_maps=Path(args.dofus_maps),
        dofus_resources=Path(args.dofus_resources),
        studio_dist=Path(args.studio_dist),
    )
    uvicorn.run(build_studio_app(cfg), host=args.host, port=args.port)


def build_harvest_runner(config: HarvestConfig, should_stop: Callable[[], bool]) -> HarvestRunner:
    """Build the desktop harvest runner the bot-control API runs in its worker.

    The API has no CLI: this factory is the only place the harvest's desktop
    wiring is assembled (focus, window, client, capture, OCR, combat, database).
    Headless — a combat pause polls the screen instead of blocking on a stdin
    handoff, and ``should_stop`` lets the API cancel the run cooperatively.
    """
    logger = Logger()
    focus_service = get_focus_service()
    focus_service.focus()
    window = find_dofus_window()
    return HarvestRunner(
        client=DofusClient(logger=logger),
        capture=capture_window,
        db=ResourceDatabase(config.db_path),
        config=config,
        logger=logger,
        grid=DofusGridMapper(ViewportConfig(window.width, window.height)),
        ocr=ocr_tooltip,
        combat_detect=detect_combat,
        tooltip_box=find_tooltip_box,
        combat_wait=_wait_for_combat,
        should_stop=should_stop,
    )


def build_path_runner(
    config: PathRunConfig,
    should_stop: Callable[[], bool],
    on_progress: Callable[[int, PathRunStep], None],
) -> PathRunner:
    """Build the desktop path runner the bot-control API runs in its worker.

    Mirrors :func:`build_harvest_runner`: the only place the path run's desktop
    wiring is assembled. ``move`` needs no window (the hotkey goes to the
    foreground); each map's harvest is built by ``build_harvest_runner`` (focus,
    window, grid, OCR, combat), and ``on_progress`` reports the current map to
    the run controller.
    """
    logger = Logger()
    return PathRunner(
        config=config,
        move_client=DofusClient(logger=logger),
        harvest_factory=build_harvest_runner,
        logger=logger,
        should_stop=should_stop,
        on_progress=on_progress,
    )


def _wait_for_combat() -> None:
    # Headless API: no terminal for the Enter handoff; the combat loop re-captures
    # after this returns, so polling until the fight clears is the resume mechanism.
    time.sleep(5)
