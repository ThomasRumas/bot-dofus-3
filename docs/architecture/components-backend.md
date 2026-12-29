# bot-dofus-3 — Components of the studio container (C4 level 3)

**Scope:** the internal breakdown of the backend (`backend/src/bot_dofus_3/`), the container described in [containers](containers.md). **Reader:** developers of the backend. **Last verified:** 2026-12-29.

The backend is a layered modular monolith with a single composition root. The dependency rule: **presentation → application → domain**; the application layer defines **ports** (protocols), the infrastructure layer **implements** them, and `bootstrap.py` is the only module that knows the concrete adapters.

```mermaid
flowchart TB
    boot["bootstrap.py — composition root<br/>the only module that knows the concretes"]

    subgraph pres["presentation/http — thin HTTP boundary"]
        routes["routes/ — bot · path ·<br/>dashboard · review · viewer"]
        appfac["app.py — create_app:<br/>routers, error translation, static mounts"]
        sch["schemas.py — pydantic boundary models"]
    end

    subgraph applic["application — use cases + ports"]
        runs["runs.py — HarvestRunController<br/>one run at a time, worker thread"]
        harv["harvest.py — HarvestRunner<br/>per-map discovery + harvest"]
        prun["path_run.py — PathRunner<br/>ordered multi-map path"]
        pgen["pathing.py — generate_route<br/>BFS + nearest neighbour + 2-opt"]
        sucase["studio.py — dashboard / review /<br/>viewer use cases"]
        ports["ports.py — StudioStore · DofusMaps ·<br/>ResourceStore · client protocols"]
        unwired["farm.py · smoke.py —<br/>not wired to the API"]
    end

    subgraph dom["domain — pure rules, no IO"]
        dgrid["grid — cell_id ↔ pixel"]
        dmov["movement — direction → hotkeys"]
        dtool["tooltip — normalise + classify"]
        dmisc["resources · window · errors"]
    end

    subgraph infras["infrastructure — adapters"]
        deskio["desktop IO — client · capture · ocr ·<br/>window · focus · logger"]
        datasrc["data access — map_resources · studio_store ·<br/>gfx_resolution · dofus_maps"]
        score["resolution — confidence · gfx_mapping ·<br/>combat (unwired)"]
        sqls["SQLAlchemy — db · models · repositories"]
    end

    appfac --> routes
    routes --> runs
    routes --> pgen
    routes --> sucase
    runs --> harv
    runs --> prun
    prun --> harv
    harv --> ports
    harv --> dgrid
    harv --> dtool
    pgen --> ports
    sucase --> ports
    sucase --> dmisc
    datasrc -.->|implements| ports
    deskio -.->|implements| ports
    sqls --> datasrc
    score --> datasrc
    boot -.->|wires ports into the app| appfac
    boot -.->|runner factories| runs
    boot --> deskio
    boot --> datasrc
```

Solid arrows are direct dependencies; dashed arrows are wiring/implementation. `dependencies.py` (presentation) reads the wired ports off `app.state` — routes never name a concrete adapter.

## Modules

### `bootstrap.py` — composition root

| Symbol | Responsibility |
| --- | --- |
| `StudioConfig` | Settings: DB path, dofus-maps JSON paths, built frontend path — all CLI-overridable. |
| `build_studio_app` | Sets the DB schema up once (`ensure_schema`, `ensure_manual_schema`), instantiates `SqliteStudioStore` + `DofusMapsLoader` + `HarvestRunController`, builds the FastAPI app. |
| `serve_studio` | `python -m bot_dofus_3.studio`: parses CLI args, runs uvicorn on localhost. |
| `build_harvest_runner` | The only place the harvest desktop wiring is assembled: platform focus (AppleScript on macOS, `SetForegroundWindow` on Windows) → find window → `DofusClient`, `capture_window`, `ResourceDatabase`, `DofusGridMapper`, `ocr_tooltip`; injects the cooperative stop. |
| `build_path_runner` | Same for path runs: `PathRunner` with a move client + a per-map harvest factory. |

### `presentation/http`

| Module | Responsibility |
| --- | --- |
| `app.py` | `create_app`: mounts the five routers, translates domain errors to HTTP **once** (404 `MapNotFound`, 400 `CellGfxNotFound`, 409 `RunAlreadyActive`/`NoActiveRun`, 422 `NoHarvestPositions`), mounts `/maps` icons and the SPA with fallback. |
| `dependencies.py` | `Annotated` aliases (`StudioStoreDep`, `DofusMapsDep`, `RunControlDep`) reading the ports from `app.state`. |
| `routes/bot.py` | `POST /api/bot/runs` (union body: single-map or path), `GET /api/bot/runs/current`, `POST /api/bot/runs/stop`. |
| `routes/path.py` | `POST /api/path`: generate the ordered route for a world + resources. |
| `routes/dashboard.py` | `GET /api/dashboard`: harvest resources with gfx pairs + confidence. |
| `routes/review.py` | Review workflow: resources, regions, resource maps, map cells, cell associate. |
| `routes/viewer.py` | Worlds, harvest positions, map-at lookup, jobs, resources. |
| `schemas.py` | Pydantic boundary models; the two run-start requests are `extra="forbid"` so the endpoint union picks the mode deterministically. |

### `application`

| Module | Responsibility |
| --- | --- |
| `runs.py` | `HarvestRunController`: thread-safe, one run at a time; spawns a daemon worker per run; cooperative stop via an event; `RunInfo` state machine (`idle/running/stopping/stopped/completed/error`); path progress reporting. `HarvestRunControl` is the protocol the API exposes. |
| `harvest.py` | `HarvestRunner.run()`: the per-map discovery-and-harvest pass (see [harvest-loop](../harvest-loop.md)); `sweep_resource()`: targeted per-resource sweep. All side effects injectable. |
| `path_run.py` | `PathRunner.run()`: replays ordered steps — per-map harvest + one cardinal hotkey move + random 3–10 s delay (not interruptible). |
| `pathing.py` | `generate_route`: harvest positions → maps + node values, component grouping, ≤30-step yield-first subset when over cap or disconnected, graph-median start, nearest-neighbour order, 2-opt improvement, walk with transit maps; `MAX_ROUTE_STEPS = 30` cap (waypoints; transit uncapped). |
| `studio.py` | Studio use cases: dashboard rows, review lookups, viewer data, `associate_cell` / `reject_association`. Domain failures are raised here, never as HTTP errors. |
| `ports.py` | Port protocols: `StudioStore`, `DofusMaps`, `ResourceStore`, `HarvestClient`, `MoveClient`, `SmokeClient`, `LoggerLike` — structural types the adapters satisfy. |
| `farm.py`, `smoke.py` | Config-driven farm loop (features 013/014) and CLI smoke-test runner (feature 011). **Not wired to the studio API** — only tests reference them; the API drives `HarvestRunner`/`PathRunner` exclusively. |

### `domain` — pure rules, no IO

| Module | Responsibility |
| --- | --- |
| `grid.py` | Resolution-independent isometric mapper: 560-cell staggered grid (`cell_id` 0..559) ↔ window pixels, fitted to the native 1270×876 playable aspect. |
| `movement.py` | `Direction` enum (N/S/E/W) → keyboard-combo map. |
| `tooltip.py` | `normalize_name` (OCR text) + `classify_tooltip` (available / depleted / …) — the harvest signal. |
| `resources.py` | `ResourceCell`, `ResourceSummary` entities exchanged with the resource database. |
| `window.py` | `Window` value object; window-relative → absolute screen coordinate conversion. |
| `errors.py` | Domain failures; the presentation layer translates them once. |

### `infrastructure` — adapters

| Module | Responsibility |
| --- | --- |
| `client.py` | `DofusClient`: all `pyautogui` IO — click (mouseDown, ~50 ms hold, mouseUp), hover, movement hotkeys, key down/up. |
| `capture.py` | `capture_window`: screenshots the Dofus window client area → PIL RGB, window-relative origin. |
| `ocr.py` | Tooltip isolation: connected dark regions holding white text (closest to the hover point), invert + NEAREST 4× upscale, then `pytesseract`. |
| `window.py` | Dofus window discovery via `pygetwindow`: shared title selection; geometry branches per platform (macOS `getWindowGeometry`, Windows `getWindowsWithTitle` — the win32 backend has no `getWindowGeometry`). |
| `focus.py` | Platform focus service: AppleScript `activate` on macOS; `Win32FocusService` (pygetwindow `SetForegroundWindow`, same title rules as discovery) on Windows. |
| `logger.py` | Timestamped log lines to stdout or a file. |
| `map_resources.py` | `ResourceDatabase`: the bot's queries into the harvested DB — map interactives, resource summaries, `cell_overrides` writes, mapping lookups. |
| `studio_store.py` | `SqliteStudioStore`: the studio's surface — review queries, manual decisions, rebuild + re-score. |
| `gfx_resolution.py` | Schema setup (`ensure_schema`, `ensure_manual_schema`) and the gfx → resource resolution pipeline. |
| `dofus_maps.py` | `DofusMapsLoader`: the dofus-maps JSON cache adapter; missing files yield empty results. |
| `confidence.py` | The tier scorer (T1–T5), single source of truth for gfx → resource confidence. |
| `combat.py` | Combat detection from red/blue positioning cells — pure image analysis; **seam exists, currently unwired** (see `bootstrap.py`). |
| `db.py`, `models.py`, `repositories.py` | SQLAlchemy engine/session scope, declarative models for the bot-owned tables, repositories (tolerate missing/legacy tables as "no data"). |
| `gfx_mapping.py` | Distribution views (`observed` / `expected`) the resolver aggregates evidence from. |

## Notes

- `HarvestRunControl` lives in `runs.py` rather than `ports.py` because `harvest.py` imports `ports.py` — defining it there would close an import cycle.
- Tests inject runner factories over fakes; the desktop concretes are only assembled in `bootstrap.py`.
