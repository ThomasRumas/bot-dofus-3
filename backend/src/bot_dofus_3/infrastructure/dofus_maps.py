"""dofus-maps JSON cache loader: the external ground-truth adapter.

Reads the cached dofus-maps.com files (harvest positions, resource list, world
metadata, tile grids) produced by ``backend/scripts/fetch_dofus_maps.py`` and
serves them in the shapes the studio's viewer and review screens consume.
Missing cache files yield empty results, never errors.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = ["DofusMapsLoader"]


class DofusMapsLoader:
    """The dofus-maps JSON cache as a :class:`~bot_dofus_3.application.ports.DofusMaps` port."""

    def __init__(
        self,
        dofus_resources: Path,
        dofus_maps: Path,
        dofus_worldmaps: Path,
        dofus_tiles: Path,
    ) -> None:
        self._dofus_resources = dofus_resources
        self._dofus_maps = dofus_maps
        self._dofus_worldmaps = dofus_worldmaps
        self._dofus_tiles = dofus_tiles

    def _resource_data(self) -> list[dict[str, Any]]:
        if not self._dofus_resources.exists():
            return []
        return json.loads(self._dofus_resources.read_text())

    def resource_entries(self, job: str | None = None) -> list[dict[str, Any]]:
        """The raw resource list, optionally filtered by harvesting job."""
        data = self._resource_data()
        if job:
            data = [r for r in data if r.get("job") == job]
        return data

    def jobs(self) -> list[str]:
        """Distinct harvesting jobs (Bûcheron, Mineur, …) from the resource list."""
        return sorted({r["job"] for r in self._resource_data() if r.get("job")})

    def world_views(self) -> list[dict[str, Any]]:
        """Visible worlds with the geometry + tile-grid metadata the tile-map projection needs."""
        if not self._dofus_worldmaps.exists():
            return []
        tile_meta = json.loads(self._dofus_tiles.read_text()) if self._dofus_tiles.exists() else {}
        out = []
        for w in json.loads(self._dofus_worldmaps.read_text()):
            if not w.get("visible"):
                continue
            t = tile_meta.get(str(w["id"]), {})
            out.append({
                "id": w["id"], "name": w.get("name", ""),
                "originX": w["originX"], "originY": w["originY"],
                "cellW": w["cellW"], "cellH": w["cellH"],
                "width": t.get("width", w.get("width")), "height": t.get("height", w.get("height")),
                "maxZoom": t.get("maxZoom", 4), "tileSize": t.get("tileSize", 256),
            })
        return out

    def harvest(self, world: int) -> list[dict[str, Any]]:
        """All harvest positions in one world: [{x, y, itemId, count}]."""
        if not self._dofus_maps.exists():
            return []
        rows = json.loads(self._dofus_maps.read_text()).get(str(world), [])
        return [
            {"x": int(r[0]), "y": int(r[1]), "itemId": int(r[2]), "count": int(r[3])}
            for r in rows if len(r) == 5
        ]
