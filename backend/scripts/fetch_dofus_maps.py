"""Download the dofus-maps.com data + assets into ``data/`` so the studio and mapping can run.

Files pulled:
  * ``data/dofus_maps_harvest.json``   per-map resource composition
  * ``data/dofus_maps_resources.json`` the 86 harvestable resources
  * ``data/dofus_maps_worldmaps.json`` per-world origin/cell geometry (tile-map projection)
  * ``data/dofus_maps_tiles.json``     per-world tile grid size / max zoom
  * ``data/maps/icons/items/<icon>.png``   resource marker icons (one per resource icon)
  * ``data/maps/icons/hints/<gfx>.png``    map-gfx marker icons (when the client DB is present)

Map terrain tiles are NOT downloaded: the viewer streams them on demand from
``https://dofus-maps.com/tiles/<worldId>/<z>/<x>_<y>.webp`` (same as dofus-maps itself).

Usage (from the repo root):
    uv run --project backend python backend/scripts/fetch_dofus_maps.py [out_dir] [--db <sqlite>]

The Docker entrypoint runs this at runtime, so the viewer works with network access.
"""

from __future__ import annotations

import sqlite3
import sys
import urllib.request
from pathlib import Path

BASE = "https://dofus-maps.com"
DATA_FILES = ("harvest.json", "resources.json", "worldmaps.json", "tiles.json")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else Path("data")


def _get(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "bot-dofus-3"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except Exception as exc:  # a missing icon/tile is not fatal
        print(f"  skip {url}: {exc}")
        return None


def _import_json(out: Path) -> dict:
    import json

    return json.loads((out / "dofus_maps_resources.json").read_text())


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in DATA_FILES:
        body = _get(f"{BASE}/data/{name}")
        if body:
            (OUT / f"dofus_maps_{name}").write_bytes(body)
            print(f"{name}: {len(body)} bytes")

    # marker icons
    icons_dir = OUT / "maps" / "icons"
    (icons_dir / "items").mkdir(parents=True, exist_ok=True)
    (icons_dir / "hints").mkdir(parents=True, exist_ok=True)

    resources = _import_json(OUT) if (OUT / "dofus_maps_resources.json").exists() else []
    for r in resources:
        icon = r.get("icon")
        if icon:
            body = _get(f"{BASE}/icons/items/{icon}.png")
            if body:
                (icons_dir / "items" / f"{icon}.png").write_bytes(body)
    print(f"items icons: downloaded for {len(resources)} resources")

    # hints icons for the map gfx ids, when the client DB is available
    db = None
    for i, a in enumerate(sys.argv):
        if a == "--db" and i + 1 < len(sys.argv):
            db = sys.argv[i + 1]
    if db and Path(db).exists():
        with sqlite3.connect(db) as conn:
            gfxs = [r[0] for r in conn.execute("SELECT DISTINCT gfx_id FROM interactions WHERE gfx_id IS NOT NULL")]
        for gfx in gfxs:
            body = _get(f"{BASE}/icons/hints/{gfx}.png")
            if body:
                (icons_dir / "hints" / f"{gfx}.png").write_bytes(body)
        print(f"hints icons: downloaded for {len(gfxs)} gfx")


if __name__ == "__main__":
    main()
