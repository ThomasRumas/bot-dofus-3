"""Run the one-map harvest loop from the command line.

Position your character on the target map in Dofus, then run::

    uv run python -m bot_dofus_3.harvest_cli --x 6 --y -29

The bot focuses Dofus and sweeps the map's resources through the grid: every cell
the database lists for each resource is hovered, its tooltip OCR'd, and the cell
clicked when the resource matches the map's harvest list and is not "Epuisé".
Clicking makes the player walk over and harvest automatically. Harvests are
separated by a configurable timeout, and a combat pause interrupts the sweep.

As the bot works it also fixes the database: each available cell whose resource
is still unknown is OCR'd, resolved to an item and recorded into ``cell_overrides``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from bot_dofus_3.services.capture import capture_window
from bot_dofus_3.services.client import DofusClient
from bot_dofus_3.services.focus import get_focus_service
from bot_dofus_3.services.gfx_mapping import load_dofus_maps
from bot_dofus_3.services.grid import DofusGridMapper, ViewportConfig
from bot_dofus_3.services.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.services.logger import Logger
from bot_dofus_3.services.map_resources import ResourceDatabase
from bot_dofus_3.services.window import find_dofus_window

__all__ = ["main"]

#: dofus-maps cache next to the database; the map's resource composition follows it
DOFUS_MAPS = "data/dofus_maps_harvest.json"


def main() -> None:
    parser = argparse.ArgumentParser(description="Harvest one Dofus map.")
    parser.add_argument("--x", type=int, required=True, help="map world x coordinate")
    parser.add_argument("--y", type=int, required=True, help="map world y coordinate")
    parser.add_argument("--db", default="data/map_resources.sqlite", help="database path")
    parser.add_argument(
        "--timeout", type=int, nargs=2, default=[5, 10], metavar=("MIN", "MAX"),
        help="inter-harvest wait bounds in seconds (default 5 10)",
    )
    parser.add_argument(
        "--debug", action="store_true",
        help="save each hovered tooltip crop to data/debug for inspection",
    )
    parser.add_argument(
        "--resource", type=int, default=None, metavar="ITEM_ID",
        help="sweep only this resource id: visit every cell the DB lists for it "
        "(any resolution status), starting from the first, and harvest the available "
        "ones (deterministic completeness check)",
    )
    parser.add_argument(
        "--show-map", action="store_true",
        help="debug: print the map's collectible cells with their resource, "
        "resolution status and confidence, then exit",
    )
    args = parser.parse_args()

    if args.show_map:
        _print_map_state(args.x, args.y, args.db)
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
        _print_map_state(args.x, args.y, args.db)


def _print_map_state(x: int, y: int, db_path: str, dofus_path: str = DOFUS_MAPS) -> None:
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


if __name__ == "__main__":
    main()
