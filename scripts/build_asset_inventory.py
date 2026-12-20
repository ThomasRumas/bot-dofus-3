"""Build the studio's asset inventory: wanted texture ids -> asset-inventory (.NET) run.

The ids are the map gfx ids (``interactions``) and the icon ids of every harvestable
(``item.icon_id``): the textures the mapping studio can actually display. Metadata for
all other graphical assets (meshes, prefabs, materials, atlases) comes from the same
scan without needing an id.

Usage:
    uv run python scripts/build_asset_inventory.py [db] [out_dir]
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

DB = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/map_resources.sqlite")
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/assets")
CONTENT = os.environ.get(
    "DOFUS_CONTENT",
    "/Volumes/DOCUMENTS/Users/thomas/Library/Application Support/Ankama/Games/dofus/DofusContent/Content",
)
TOOL = Path("tools/asset-inventory/bin/Release/net8.0/asset-inventory")


def main() -> None:
    if not Path(CONTENT).exists():
        print(f"client content not found: {CONTENT} (set DOFUS_CONTENT)", file=sys.stderr)
        raise SystemExit(1)
    with sqlite3.connect(DB) as conn:
        gfx = {
            r[0] for r in conn.execute("SELECT DISTINCT gfx_id FROM interactions WHERE gfx_id > 0")
        }
        icons = {r[0] for r in conn.execute("SELECT DISTINCT icon_id FROM item WHERE icon_id > 0")}
    OUT.mkdir(parents=True, exist_ok=True)
    ids_file = OUT / "asset_ids.txt"
    ids_file.write_text("\n".join(str(i) for i in sorted(gfx | icons)) + "\n")
    print(f"ids: {len(gfx)} gfx + {len(icons)} icons -> {ids_file}")
    env = dict(os.environ, DOTNET_ROOT=os.path.expanduser("~/.dotnet"))
    result = subprocess.run([str(TOOL), CONTENT, str(OUT), str(ids_file)], env=env)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
