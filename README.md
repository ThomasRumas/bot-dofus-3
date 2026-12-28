# bot-dofus-3

A study to automate harvesting resources on [Dofus 3.0](https://www.dofus.com) using only
**computer vision and desktop automation** — driving the game the way a real human would,
through the screen and keyboard rather than any game private API.

The goal is a bot that *sees* the game and reacts to it, without hooking into the client.

## State of the project

This is an early-stage research project. What works today:

- **Interaction.** Moving the character (cardinal directions), clicking on the screen, and
  bringing the Dofus window into focus.
- **Vision.** Tooltip OCR (hover tooltips, box isolation) and combat detection
  (red/blue positioning cells).
- **Harvest.** A one-map loop that sticks to one resource and grid-sweeps every cell the
  database lists for it **once** (targets come from the DB via the grid mapper — no
  screen scanning; session-only memory — a visited cell is never revisited),
  harvests the available ones, then moves on to the next resource of the map, and fixes
  the resource database as it goes. A fight pauses the bot until you resume.
- **Isometric grid mapper.** Resolution-independent `cell_id` <-> window pixels.

What is **not** done yet: multi-map routing is config-driven only (no autonomous navigation).

## How it works

The code is split into layers under `backend/src/bot_dofus_3/` (the Python project
root is `backend/`): `domain/` (pure rules), `application/` (use cases + ports),
`infrastructure/` (adapters), `presentation/` (the HTTP studio) and a single
`bootstrap.py` composition root that wires the concretes together:

| Layer / module | Responsibility |
| --- | --- |
| `domain/movement`, `domain/grid` | Direction (N/S/W/E) to keyboard-combo mapping; resolution-independent isometric `cell_id` <-> pixel mapper. |
| `domain/tooltip`, `domain/resources`, `domain/window`, `domain/errors` | Tooltip classification + name normalisation; resource entities; window geometry; domain errors. |
| `application/farm`, `application/harvest`, `application/smoke` | The config-driven farming loop, the one-map harvest loop / resource sweep, the smoke-test runner. |
| `application/studio`, `application/runs`, `application/ports` | The studio use cases (dashboard, viewer, review), the single-run control the bot API drives, and the port protocols they depend on. |
| `infrastructure/client`, `infrastructure/capture`, `infrastructure/ocr`, `infrastructure/combat` | All real input via `pyautogui` (clicks, movement hotkeys); window capture; tooltip isolation + OCR; fight detection. |
| `infrastructure/window`, `infrastructure/focus`, `infrastructure/logger` | Locates the Dofus window; brings it to the foreground (macOS via AppleScript); timestamped log lines to stdout or a file. |
| `infrastructure/map_resources`, `infrastructure/gfx_resolution`, `infrastructure/studio_store`, `infrastructure/dofus_maps` | The harvested map resource database (gfx/cell -> resource); global gfx -> resource resolution (observations, candidates, statused mappings, conflicts); the studio's SQLite surface; the dofus-maps JSON cache. |
| `presentation/http` | The studio's FastAPI app: thin routers, boundary schemas; serves the built Vue frontend (`frontend/dist`) with SPA fallback. |

`studio/` is the only entry point (`python -m bot_dofus_3.studio`); it delegates the
wiring to `bootstrap.py`. The bot itself is driven only through the API it serves.

## Requirements

- **Python 3.14** (managed through [uv](https://docs.astral.sh/uv/)).
- **NodeJS 24** for the frontend part
- **uv** to install dependencies and run the project.
- **Tesseract OCR** installed on your system (needed once vision is wired in):
  - Windows: `winget install --id tesseract-ocr.tesseract -e`
  - macOS: `brew install tesseract`
  - Debian/Ubuntu: `sudo apt install tesseract-ocr`
- **macOS accessibility permission.** `pyautogui` must be allowed to send keyboard/mouse
  events. Grant it under *System Settings → Privacy & Security → Accessibility*.

## Installation

Clone the repo, then install the dependencies (the uv project lives in `backend/`):

```bash
cd backend
uv sync
```

Commands below are run from the repo root with `--project backend` unless stated
otherwise, so the `data/` and `examples/` folders resolve at their repo-root locations.

## Building the harvest database

The bot needs a database of which resource sits on which map cell. The client does not ship
that join, so it is reconstructed locally. The whole data job runs in **Docker** (it needs the
.NET client extractor); results are written to a folder on your machine, never into the image.

```bash
# <dofus-folder> is the install that contains Content/ (or DofusContent/Content)
./docker/run-data-job.sh "/path/to/your/dofus-folder" ./data
```

That builds the image and runs three idempotent steps into `./data`:

1. **extract** the client database (`map_resources.sqlite`),
2. **fetch** the dofus-maps cache (`dofus_maps_harvest.json`, `dofus_maps_resources.json`,
   `dofus_maps_worldmaps.json`, `dofus_maps_tiles.json`) and the marker icons (`maps/icons/`),
3. **resolve** the global gfx → resource mapping (`gfx_observations`, `gfx_resource_candidates`,
   `gfx_resource_mapping`, `gfx_mapping_conflicts` tables — results stay in the database,
    only a stdout summary is printed): every map comparison
   contributes evidence to one global knowledge base, and each association gets a status
   (CONFIRMED / PROBABLE / AMBIGUOUS / EXCEPTION / CANDIDATE / UNKNOWN) with confidence.
   Superseded guess tables (`gfx_resources`, `cell_noise`, `dofus_guess`, `gfx_mapping`,
   `map_resource`) are dropped; raw data is never touched.

The same steps run locally with `uv` if you prefer (see
`docs/data/harvest-resources.md` §6 for the details and the mermaid flow). The bot itself is
started the same way and driven through the API the studio serves.

## Usage

The bot is driven only through the studio's HTTP API — there is no user-facing CLI. Start the
server (position your character on the target map first):

```bash
uv run --project backend python -m bot_dofus_3.studio   # http://127.0.0.1:8000
```

Then control the single harvest run over `/api/bot`; every endpoint returns one run-info
shape (`state` idle/running/stopping/stopped/completed/error, the map coordinates, `result`,
`error`):

```bash
curl -X POST http://127.0.0.1:8000/api/bot/runs -H 'content-type: application/json' \
    -d '{"map_x": 6, "map_y": -29}'    # start a run on that map
curl http://127.0.0.1:8000/api/bot/runs/current         # monitor it
curl -X POST http://127.0.0.1:8000/api/bot/runs/stop    # stop it
```

Only one run is active at a time (the physical client): starting while a run is active
returns 409, and so does stopping when no run is active. A failed run (e.g. the Dofus window
is not found) ends in `error` with the message and can be restarted. Stop is cooperative: the
runner ends at its next checkpoint — between cells or between resource rounds — and the run
ends `stopped` carrying its partial result.

When a fight appears (red/blue cells) the run pauses and polls the screen until the fight
clears; a requested stop then lands at the next checkpoint.

See `docs/harvest-loop.md` for the full flow diagram.

## Development

Run the tests, linter and type checker from the `backend/` project root:

```bash
cd backend
uv run pytest          # test suite
uv run ruff check .    # linter
uv run ty check .      # type checker
```

## GFX Mapping Administration Studio

A local web interface for the human side of `GFX_ID → RESOURCE_ID` validation, trimmed to
three screens:

- **Dashboard** — the harvest resources (the 86 Dofus Maps lists) with their gfx
  associations, tiered confidence and status.
- **Review** — pick a resource, filter by region, list the maps that reference it, and
  confirm cells on the map grid: confirming a cell validates its `gfx_id → RESOURCE_ID`
  association globally.
- **Map viewer** — a dofus-maps tile viewer with per-resource harvest overlays.

Administrator decisions are stored as manual evidence (`gfx_manual_associations`) and
re-applied by the tier scorer on every rebuild.

The UI is a Vue SPA (`frontend/`); in prod the studio process serves the built app
(`frontend/dist`) next to the API and the map icons. Build it once, then start the studio
from the repo root:

```bash
cd frontend && npm install && npm run build   # once; outputs frontend/dist
cd ..
uv run --project backend python -m bot_dofus_3.studio   # http://127.0.0.1:8000
```

For frontend development, run the Vite dev server instead — it proxies `/api` and `/maps`
to the studio on :8000 (start the backend in a second terminal):

```bash
cd frontend && npm run dev   # http://127.0.0.1:5173
```

See `docs/studio.md` for the data model, confidence tiers and limits.

## Disclaimer

This project is a research/study tool. Automating play may violate Dofus's rules of service;
use it at your own risk and only on accounts you own.
