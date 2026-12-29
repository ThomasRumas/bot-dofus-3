# bot-dofus-3 — Containers (C4 level 2)

**Scope:** the runnable units and data stores of the system and how they communicate. The backend's internal layering is out of scope — see [components-backend](components-backend.md). **Reader:** developers, leads. **Last verified:** 2026-12-29.

Everything runs on the operator's machine. The studio is a **single FastAPI process** that serves both the REST API and the built Vue SPA; harvest runs execute in a background worker thread of that process and drive the Dofus client through the OS. The SQLite database and the dofus-maps JSON cache are the system's two stores; both are produced offline by the Docker data job.

```mermaid
flowchart LR
    op([Operator])

    subgraph repo["bot-dofus-3 (one machine)"]
        spa["Vue SPA<br/>frontend/dist, static assets<br/>Bot · Dashboard · Viewer · Review"]
        api["Studio API process<br/>FastAPI + uvicorn, 127.0.0.1:8000<br/>REST API + static serving<br/>+ harvest run worker thread"]
        sqlite[("map_resources.sqlite<br/>data/")]
        cache["dofus_maps_*.json + map icons<br/>data/"]
        job["Docker data job<br/>extract → fetch → resolve<br/>offline, docker/run-data-job.sh"]
    end

    dofus["Dofus 3 client<br/>desktop app"]
    tess["Tesseract OCR"]
    install["Dofus client install<br/>Content/"]
    dm["dofus-maps.com"]

    op -->|"browser, HTTP"| spa
    spa -->|"JSON /api/*, same origin"| api
    api -->|"SQL, SQLAlchemy"| sqlite
    api -->|"file reads"| cache
    api -->|"pyautogui input + screenshots,<br/>platform window focus"| dofus
    api -->|"subprocess, per tooltip"| tess
    job -->|"reads Unity bundles,<br/>.NET extractor"| install
    job -->|"HTTPS fetch"| dm
    job -->|"writes"| sqlite
    job -->|"writes"| cache
```

## Elements

| Element | Kind | Responsibility | Technology |
| --- | --- | --- | --- |
| Vue SPA | Container (static assets) | Four screens: bot launch + run control (`/`), dashboard (`/dashboard`), map viewer (`/viewer`), review (`/review`); polls run status every 2 s while a run is active | Vue 3, Pinia, vue-router, Leaflet, Tailwind |
| Studio API process | Container (runnable) | REST API (bot run control, path generation, dashboard, review, viewer), serves the built SPA + map icons, runs harvests in a worker thread, owns the run state machine (`idle/running/stopping/stopped/completed/error`) | Python 3.14, FastAPI, uvicorn |
| map_resources.sqlite | Container (data store) | Extracted client game data (maps, interactions, resources, i18n…) + bot-owned tables: runtime cell confirmations (`cell_overrides`), gfx resolution (`gfx_resource_mapping`…), manual associations | SQLite; SQLAlchemy for the bot-owned tables |
| dofus-maps cache | Container (data store) | Harvest positions, resource list, world metadata, tile grids + marker icons; missing files yield empty results, never errors | JSON files + PNG icons |
| Docker data job | Container (offline batch) | Builds the two stores: 1. extract the client DB, 2. fetch dofus-maps cache, 3. resolve gfx → resource. Results go to a mounted folder, never into the image | Docker, .NET map-extractor, Python scripts |

## Interactions

- Operator → SPA: browser HTTP, synchronous.
- SPA → API: JSON over `/api/*`; in production same-origin (the studio serves `frontend/dist` with SPA fallback via `SpaStaticFiles`). In development, Vite serves on :5173 and proxies `/api` and `/maps` to the studio.
- API → SQLite / cache: SQL and file reads on every request and inside every run; the cache loader tolerates missing files.
- API worker → Dofus client / Tesseract: synchronous OS-level IO, only while a run is active.
- Data job → stores: writes only, offline; the studio never invokes it.

## Notes

- **One run at a time**: the controller rejects a second start with 409 — the physical client cannot do two.
- The worker is a daemon thread; a runner failure becomes run state `error` carrying the message and never crashes the server.
- If `frontend/dist` is missing at startup, the studio logs a warning and serves the API only.
- The full dependency inventory (tools, libraries, external data) lives in [dependencies](../dependencies.md).
