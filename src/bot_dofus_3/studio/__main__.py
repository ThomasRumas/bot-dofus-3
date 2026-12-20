"""Entry point: ``uv run python -m bot_dofus_3.studio`` serves the studio on localhost."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from bot_dofus_3.studio.app import create_app
from bot_dofus_3.studio.config import StudioConfig


def main() -> None:
    parser = argparse.ArgumentParser(description="Dofus GFX Mapping Administration Studio")
    parser.add_argument("--db", default="data/map_resources.sqlite")
    parser.add_argument("--sprites", default="data/sprites")
    parser.add_argument("--assets-db", default="data/assets/assets.sqlite")
    parser.add_argument("--dofus-maps", default="data/dofus_maps_harvest.json")
    parser.add_argument("--dofus-resources", default="data/dofus_maps_resources.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    cfg = StudioConfig(
        db_path=Path(args.db),
        sprites_dir=Path(args.sprites),
        assets_db=Path(args.assets_db),
        dofus_maps=Path(args.dofus_maps),
        dofus_resources=Path(args.dofus_resources),
    )
    uvicorn.run(create_app(cfg), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
