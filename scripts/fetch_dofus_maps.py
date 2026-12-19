"""Download the dofus-maps.com data files into ``data/`` so the mapping can be rebuilt.

The site is a static SPA; it publishes two JSON files we rely on:
  * ``harvest.json``  per-map resource composition  {(worldMap): [[x, y, itemId, count, flag], ...]}
  * ``resources.json`` the 86 harvestable resources  [{id, name, level, jobId, job, icon, total, approx}]

Usage:
    uv run python scripts/fetch_dofus_maps.py [out_dir]

Re-run any time the site updates; the files are versioned by the site's own ``?v=`` cache buster.
"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

BASE = "https://dofus-maps.com/data"
FILES = ("harvest.json", "resources.json")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        url = f"{BASE}/{name}"
        req = urllib.request.Request(url, headers={"User-Agent": "bot-dofus-3"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
        path = OUT / f"dofus_maps_{name}"
        path.write_bytes(body)
        print(f"{name}: {len(body)} bytes -> {path}")


if __name__ == "__main__":
    main()
