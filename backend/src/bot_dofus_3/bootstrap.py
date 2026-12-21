"""Composition root: the only module that knows the concrete implementations.

Reads settings in one pass (``StudioConfig`` from CLI arguments and defaults),
instantiates the infrastructure adapters, wires the ports into the app and runs
the CLI flows. The startup schema setup happens once here, before app creation.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from bot_dofus_3.application.farm import FarmRunner, load_farm_config
from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.domain.grid import DofusGridMapper, ViewportConfig
from bot_dofus_3.infrastructure.capture import capture_window
from bot_dofus_3.infrastructure.client import DofusClient
from bot_dofus_3.infrastructure.combat import detect_combat
from bot_dofus_3.infrastructure.dofus_maps import DofusMapsLoader
from bot_dofus_3.infrastructure.focus import get_focus_service
from bot_dofus_3.infrastructure.gfx_mapping import load_dofus_maps
from bot_dofus_3.infrastructure.gfx_resolution import ensure_manual_schema, ensure_schema
from bot_dofus_3.infrastructure.logger import Logger
from bot_dofus_3.infrastructure.map_resources import ResourceDatabase
from bot_dofus_3.infrastructure.ocr import find_tooltip_box, ocr_tooltip
from bot_dofus_3.infrastructure.studio_store import SqliteStudioStore
from bot_dofus_3.infrastructure.window import find_dofus_window
from bot_dofus_3.presentation.http.app import create_app

__all__ = [
    "DOFUS_MAPS",
    "StudioConfig",
    "build_studio_app",
    "print_map_state",
    "run_farm_loop",
    "run_harvest_cli",
    "serve_studio",
]

#: dofus-maps cache next to the database; the map's resource composition follows it
DOFUS_MAPS = "data/dofus_maps_harvest.json"

DATA = Path("data")


@dataclass(frozen=True)
class StudioConfig:
    """Studio settings: where the data lives. All paths overridable from the CLI."""

    db_path: Path = DATA / "map_resources.sqlite"
    cache_dir: Path = DATA / "assets" / "cache"
    dofus_maps: Path = DATA / "dofus_maps_harvest.json"
    dofus_resources: Path = DATA / "dofus_maps_resources.json"
    dofus_worldmaps: Path = DATA / "dofus_maps_worldmaps.json"
    dofus_tiles: Path = DATA / "dofus_maps_tiles.json"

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
    return create_app(store, maps, cfg.db_path.parent / "maps")


def serve_studio() -> None:
    """``python -m bot_dofus_3.studio``: serve the studio on localhost."""
    parser = argparse.ArgumentParser(description="Dofus GFX Mapping Administration Studio")
    parser.add_argument("--db", default="data/map_resources.sqlite")
    parser.add_argument("--dofus-maps", default="data/dofus_maps_harvest.json")
    parser.add_argument("--dofus-resources", default="data/dofus_maps_resources.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    cfg = StudioConfig(
        db_path=Path(args.db),
        dofus_maps=Path(args.dofus_maps),
        dofus_resources=Path(args.dofus_resources),
    )
    uvicorn.run(build_studio_app(cfg), host=args.host, port=args.port)


def run_farm_loop(config_path: str = "examples/farm_example.json") -> None:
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


def run_harvest_cli(args: argparse.Namespace) -> None:
    """Run what ``harvest_cli`` parsed: the map view, or the wired harvest loop."""
    if args.show_map:
        print_map_state(args.x, args.y, args.db)
        return

    logger = Logger()
    focus_service = get_focus_service()
    focus_service.focus()

    config = HarvestConfig(
        map_x=args.x,
        map_y=args.y,
        db_path=args.db,
        timeout=(args.timeout[0], args.timeout[1]),
        debug_dir="data/debug" if args.debug else None,
    )
    window = find_dofus_window()
    grid = DofusGridMapper(ViewportConfig(window.width, window.height))
    runner = HarvestRunner(
        client=DofusClient(logger=logger),
        capture=capture_window,
        db=ResourceDatabase(args.db),
        config=config,
        logger=logger,
        grid=grid,
        ocr=ocr_tooltip,
        combat_detect=detect_combat,
        tooltip_box=find_tooltip_box,
    )
    if args.resource is not None:
        # explicit request: visit every cell the DB lists for that resource,
        # even at weak resolution status, starting from the first one
        result = runner.sweep_resource(args.resource, include_weak=True)
        print(
            f"Sweep resource {args.resource}: harvested {result['harvested']} "
            f"of {result['available']} available."
        )
    else:
        result = runner.run()
        print(f"Harvested {result['harvested']} resource(s) over {result['rounds']} round(s).")

    if args.debug:
        # One command shows everything: print the map after the debug run.
        print_map_state(args.x, args.y, args.db)


def print_map_state(x: int, y: int, db_path: str, dofus_path: str = DOFUS_MAPS) -> None:
    """Print the map's collectible cells (one row per resource) with their resolution status.

    Everything the reference allows is shown: runtime-verified cells, resolved gfx
    mappings with status and confidence, and cells whose gfx has no resolved resource.
    Resources Dofus Maps does not list for this map are hidden (unless the bot
    confirmed them in game) — the map's composition follows the reference. The bot's
    sweep targets only PROBABLE/CONFIRMED associations; this view is for inspection.
    """
    rank = {"RUNTIME": 0, "CONFIRMED": 0, "PROBABLE": 1, "EXCEPTION": 2, "AMBIGUOUS": 3, "CANDIDATE": 4}
    expected: set[int] = set()
    if Path(dofus_path).is_file():
        for (_world, ex, ey), counts in load_dofus_maps(dofus_path).items():
            if (ex, ey) == (x, y):
                expected.update(counts)
    db = ResourceDatabase(db_path)
    names = {s.item_id: (s.name_fr or s.name_en) for s in db.get_resource_summary(x, y)}
    by_item: dict[int, tuple[set[int], str, float]] = {}
    unknown: dict[int | None, set[int]] = {}  # gfx_id -> cells without a resolved resource
    for cell in db.get_map_resources(x, y):
        override = db.cell_resource(cell.map_id, cell.cell_id)
        if override is not None:
            item, status, conf = override, "RUNTIME", 1.0
        else:
            resolved = db.mapping_of(cell.gfx_id)
            if resolved is None:
                unknown.setdefault(cell.gfx_id, set()).add(cell.cell_id)
                continue
            item, status, conf = resolved
            if expected and item not in expected:
                continue  # Dofus Maps: this resource is not on this map
        cells, prev_status, prev_conf = by_item.get(item, (set(), "", 0.0))
        cells.add(cell.cell_id)
        if rank.get(status, 5) < rank.get(prev_status, 5) or conf > prev_conf:
            by_item[item] = (cells, status, conf)
        else:
            by_item[item] = (cells, prev_status, prev_conf)
    print(f"Map ({x},{y}) — collectible cells by resource:")
    for item_id, (cells, status, conf) in sorted(by_item.items()):
        label = names.get(item_id) or f"item {item_id}"
        print(f"  {label} (item {item_id}): cells {sorted(cells)} [{status} conf {conf:.2f}]")
    for gfx, cells in sorted(unknown.items(), key=lambda kv: (kv[0] is not None, kv[0] or 0)):
        print(f"  unknown gfx {gfx}: cells {sorted(cells)}")
