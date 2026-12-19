"""Run the one-map harvest loop from the command line.

Position your character on the target map in Dofus, then run::

    uv run python -m bot_dofus_3.harvest_cli --x 6 --y -29

The bot focuses Dofus, presses ``Y`` to reveal the interactive halos, hovers each
halo, OCRs the tooltip, and clicks when the resource matches the map's harvest
list and is not "Epuisé". Clicking makes the player walk over and harvest
automatically. Harvests are separated by a configurable timeout.

This is a read-only database run: it uses the map's harvest names but does not
write confirmations yet.
"""

from __future__ import annotations

import argparse

from bot_dofus_3.services.capture import capture_window
from bot_dofus_3.services.client import DofusClient
from bot_dofus_3.services.focus import get_focus_service
from bot_dofus_3.services.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.services.logger import Logger
from bot_dofus_3.services.map_resources import ResourceDatabase

__all__ = ["main"]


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
    args = parser.parse_args()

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
    runner = HarvestRunner(
        client=DofusClient(logger=logger),
        capture=capture_window,
        db=ResourceDatabase(args.db),
        config=config,
        logger=logger,
    )
    result = runner.run()
    print(f"Harvested {result['harvested']} resource(s) over {result['rounds']} round(s).")


if __name__ == "__main__":
    main()
