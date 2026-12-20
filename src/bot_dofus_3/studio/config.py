"""Studio configuration: where the data lives. All paths overridable from the CLI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DATA = Path("data")


@dataclass(frozen=True)
class StudioConfig:
    db_path: Path = DATA / "map_resources.sqlite"
    sprites_dir: Path = DATA / "sprites"
    assets_db: Path = DATA / "assets" / "assets.sqlite"
    cache_dir: Path = DATA / "assets" / "cache"
    dofus_maps: Path = DATA / "dofus_maps_harvest.json"
    dofus_resources: Path = DATA / "dofus_maps_resources.json"
    dofus_worldmaps: Path = DATA / "dofus_maps_worldmaps.json"
    dofus_tiles: Path = DATA / "dofus_maps_tiles.json"

    @property
    def maps_path(self) -> Path | None:
        return self.dofus_maps if self.dofus_maps.exists() else None
