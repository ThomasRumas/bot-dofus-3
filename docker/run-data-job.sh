#!/usr/bin/env bash
# Build the data-prep image and run it against a local Dofus 3 install.
#
# Usage:
#   ./docker/run-data-job.sh <path-to-dofus-folder> [data-output-dir]
#
# <path-to-dofus-folder> is the folder that contains the client Content/ (or
# DofusContent/Content). It is mounted read-only at /dofus inside the image.
# [data-output-dir] defaults to ./data and is where map_resources.sqlite, the
# dofus-maps cache and the mapping report are written (on your machine, not in
# the image).
set -euo pipefail

DOFUS_DIR="${1:?usage: docker/run-data-job.sh <path-to-dofus-folder> [data-output-dir]}"
DATA_DIR="${2:-$(pwd)/data}"

if [ ! -d "$DOFUS_DIR" ]; then
    echo "ERROR: Dofus folder not found: $DOFUS_DIR" >&2
    exit 1
fi
mkdir -p "$DATA_DIR"

echo "Building bot-dofus-data image ..."
docker build -t bot-dofus-data -f docker/Dockerfile .

echo "Running the data-prep job ..."
docker run --rm \
    -v "$DOFUS_DIR:/dofus:ro" \
    -v "$DATA_DIR:/data" \
    -e DATA_DIR=/data \
    bot-dofus-data