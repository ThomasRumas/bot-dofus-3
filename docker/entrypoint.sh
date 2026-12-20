#!/usr/bin/env bash
# Runs the full data-prep pipeline against a mounted Dofus 3 client install:
#   1. extract the client database        -> $DATA_DIR/map_resources.sqlite
#   2. fetch the dofus-maps cache         -> $DATA_DIR/dofus_maps_*.json
#   3. build the gfx -> resource mapping  -> $DATA_DIR/gfx_resolution_report.csv
#      (global evidence-based resolution: observations, candidates, statused mappings,
#      conflicts; superseded guess tables are dropped)
#
# Env:
#   DOFUS_CONTENT  path (inside the container) to the client "Content" folder.
#                  If unset, /dofus/Content and /dofus/DofusContent/Content are tried.
#   DATA_DIR       where every result is written (mounted volume). Default /data.
set -euo pipefail

DATA_DIR="${DATA_DIR:-/data}"

# Locate the Content folder: explicit override first, then the two common layouts.
DOFUS_CONTENT="${DOFUS_CONTENT:-}"
if [ -z "$DOFUS_CONTENT" ]; then
    for cand in /dofus/Content /dofus/DofusContent/Content; do
        if [ -d "$cand" ]; then DOFUS_CONTENT="$cand"; break; fi
    done
fi
if [ -z "$DOFUS_CONTENT" ] || [ ! -d "$DOFUS_CONTENT" ]; then
    echo "ERROR: no Dofus 'Content' folder found." >&2
    echo "Mount your Dofus folder at /dofus (it must contain Content/ or DofusContent/Content/)," >&2
    echo "or set DOFUS_CONTENT to the Content directory inside the container." >&2
    exit 1
fi

mkdir -p "$DATA_DIR"
echo "Dofus Content : $DOFUS_CONTENT"
echo "Data output   : $DATA_DIR"

# The venv uv sync built at image build time; using it directly means the job
# needs no network and no re-sync at runtime.
PY="/app/.venv/bin/python"

echo "== [1/3] extracting the client database =="
/opt/map-extractor/map-extractor "$DOFUS_CONTENT" "$DATA_DIR/map_resources.sqlite"

echo "== [2/3] fetching dofus-maps data + icons =="
"$PY" scripts/fetch_dofus_maps.py "$DATA_DIR" --db "$DATA_DIR/map_resources.sqlite"

echo "== [3/3] building the gfx -> resource mapping =="
"$PY" scripts/build_gfx_mapping.py \
    "$DATA_DIR/map_resources.sqlite" \
    "$DATA_DIR/dofus_maps_harvest.json" \
    "$DATA_DIR/gfx_resolution_report.csv"

echo "Done. Results are in: $DATA_DIR"