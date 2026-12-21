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

Argument parsing stays here; the wiring and the run live in
:mod:`bot_dofus_3.bootstrap`.
"""

from __future__ import annotations

import argparse

from bot_dofus_3 import bootstrap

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

    bootstrap.run_harvest_cli(args)


if __name__ == "__main__":
    main()
