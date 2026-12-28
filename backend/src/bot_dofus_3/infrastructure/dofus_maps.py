"""dofus-maps JSON cache loader: the external ground-truth adapter.

Reads the cached dofus-maps.com files (harvest positions, resource list, world
metadata, tile grids) produced by ``backend/scripts/fetch_dofus_maps.py`` and
serves them in the shapes the studio's viewer and review screens consume.
Missing cache files yield empty results, never errors; malformed rows are
skipped with one warning per file instead of raising deep inside a request.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

__all__ = ["DofusMapsLoader"]


def _int_or_none(value: object) -> int | None:
    if isinstance(value, int | float | str):
        try:
            return int(value)
        except (ValueError, OverflowError):
            return None
    return None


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

    def _json(self, path: Path) -> dict[str, Any] | list[Any] | None:
        """The parsed cache file; None when the file is missing."""
        if not path.exists():
            return None
        return json.loads(path.read_text())

    @staticmethod
    def _report(path: Path, skipped: int) -> None:
        """One warning per file when rows were skipped (corrupt cache is visible)."""
        if skipped:
            logger.warning("dofus_maps.malformed_rows file=%s skipped=%d", path, skipped)

    def _resource_data(self) -> list[dict[str, Any]]:
        data = self._json(self._dofus_resources)
        if data is None:
            return []
        if not isinstance(data, list):
            self._report(self._dofus_resources, 1)  # whole file is the wrong shape
            return []
        # A resource row needs an id (the join key) and a name (the display key).
        good = [
            r
            for r in data
            if isinstance(r, dict)
            and _int_or_none(r.get("id")) is not None
            and isinstance(r.get("name"), str)
        ]
        self._report(self._dofus_resources, len(data) - len(good))
        return good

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
        data = self._json(self._dofus_worldmaps)
        if data is None:
            return []
        rows = data if isinstance(data, list) else []
        tile_meta = self._json(self._dofus_tiles)
        if not isinstance(tile_meta, dict):
            tile_meta = {}
        out: list[dict[str, Any]] = []
        skipped = 0
        for w in rows:
            if not isinstance(w, dict) or not w.get("visible"):
                continue
            # A world without id + geometry cannot be projected: skipped, never raised.
            if _int_or_none(w.get("id")) is None or any(
                key not in w for key in ("originX", "originY", "cellW", "cellH")
            ):
                skipped += 1
                continue
            t = tile_meta.get(str(w["id"]), {})
            if not isinstance(t, dict):
                t = {}
            out.append({
                "id": w["id"], "name": w.get("name", ""),
                "originX": w["originX"], "originY": w["originY"],
                "cellW": w["cellW"], "cellH": w["cellH"],
                "width": t.get("width", w.get("width")), "height": t.get("height", w.get("height")),
                "maxZoom": t.get("maxZoom", 4), "tileSize": t.get("tileSize", 256),
            })
        self._report(self._dofus_worldmaps, skipped)
        return out

    def harvest(self, world: int) -> list[dict[str, Any]]:
        """All harvest positions in one world: [{x, y, itemId, count}]."""
        data = self._json(self._dofus_maps)
        rows = data.get(str(world), []) if isinstance(data, dict) else []
        out: list[dict[str, Any]] = []
        skipped = 0
        for r in rows:
            # Only the exact 5-field rows are harvest positions; the 6-field rows
            # are dofus-maps' approximate (per-sub-area) fish placements.
            if not isinstance(r, list) or len(r) != 5:
                continue
            x, y, item, count = (_int_or_none(v) for v in r[:4])
            if x is None or y is None or item is None or count is None:
                skipped += 1
                continue
            out.append({"x": x, "y": y, "itemId": item, "count": count})
        self._report(self._dofus_maps, skipped)
        return out
