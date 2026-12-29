# Dependencies

**Scope:** everything the project needs — system tools, backend and frontend libraries, external data sources — and what each is used for. **Reader:** anyone setting up the project or changing a dependency. **Last verified:** 2026-12-29.

At runtime the system talks to almost nothing outside the machine: no database server, no queue, no cloud. The only external touchpoints are the OS desktop (the Dofus client, Tesseract) and — offline, in the data job — the Dofus client install and dofus-maps.com.

## System requirements

| Requirement | Version / source | Used for |
| --- | --- | --- |
| Python | `>=3.14` (`backend/pyproject.toml`), managed through [uv](https://docs.astral.sh/uv/) | The backend and the data-job scripts |
| uv | latest | Install deps (`uv sync` in `backend/`), run the studio and scripts |
| Node.js | `^22.18.0 \|\| >=24.12.0` (`frontend/package.json` engines; README says 24) | Frontend build (`npm run build` → `frontend/dist`) and dev server |
| Tesseract OCR | system binary + `fra` traineddata (`brew install tesseract` / `winget` / `apt`) | Tooltip OCR — invoked per hover by `pytesseract` with `--psm 6 --oem 1`, language `fra` (`HarvestConfig.language`) |
| macOS Accessibility permission | System Settings → Privacy & Security | `pyautogui` may only send keyboard/mouse events once granted |
| osascript (macOS) | part of the OS | Window focus: `tell application "Dofus" to activate` (`infrastructure/focus.py`). Windows focus uses pygetwindow's win32 backend (`SetForegroundWindow`) instead — no extra system tool. |
| Docker | any recent | The offline data job (`docker/run-data-job.sh`); the image bundles the .NET `map-extractor` |

## Backend runtime dependencies (`backend/pyproject.toml`)

| Dependency | Version | Used for |
| --- | --- | --- |
| `fastapi` | `>=0.168.3` | The studio's HTTP layer: routers, `Annotated` dependency injection, exception handlers, pydantic boundary schemas |
| `uvicorn[standard]` | `>=0.58.0` | ASGI server (`bootstrap.serve_studio`, localhost:8000) |
| `pyautogui` | `>=0.9.54` | All desktop IO: click (mouseDown/hold/mouseUp), hover, movement hotkeys, window screenshots (`infrastructure/client.py`, `capture.py`) |
| `pygetwindow` | `>=0.0.9` | Dofus window discovery (`infrastructure/window.py`). The two backends differ: macOS (Quartz) exposes `getAllTitles` + `getWindowGeometry`; Windows (ctypes/user32) exposes `getAllTitles` + `getWindowsWithTitle` but **no** `getWindowGeometry` — `window.py` branches on the platform. Declares no dependencies of its own. |
| `pyobjc-framework-quartz` | `>=12; sys_platform == "darwin"` | The Quartz `CGWindowListCopyWindowInfo` backend pygetwindow uses on macOS — pygetwindow imports it but declares nothing, so we declare it |
| `pytesseract` | `>=0.3.13` | OCR bindings to the Tesseract binary (`infrastructure/ocr.py`) |
| `numpy` | `>=2.5.5` | Pixel arrays for tooltip-box isolation and combat detection |
| `scipy` | `>=1.18.1` | Connected-component labelling (`ndimage.label`) — finds the dark tooltip box in a frame |
| `sqlalchemy` | `>=2.1.10` | ORM surface for the bot-owned tables (`infrastructure/db.py`, `models.py`, `repositories.py`); extracted client tables stay raw SQL |

> **Note:** `PIL` (Pillow) is imported directly (`infrastructure/ocr.py`, `capture.py`, `application/harvest.py`) but is **not** a declared dependency — it arrives transitively via `pytesseract`. If that ever changes, add `pillow` explicitly.

## Backend dev dependencies (`[dependency-groups].dev`)

| Dependency | Used for |
| --- | --- |
| `pytest` | Test suite (`cd backend && uv run pytest`) |
| `hypothesis` | Property-based tests |
| `httpx` | FastAPI `TestClient` transport (API tests) |
| `ruff` | Linter + formatter (`uv run ruff check .`) |
| `ty` | Type checker (`uv run ty check .`) |

## Frontend runtime dependencies (`frontend/package.json`)

| Dependency | Used for |
| --- | --- |
| `vue` ^3.5 | UI framework (4 views: Bot, Dashboard, Viewer, Review) |
| `vue-router` ^5 | Routes `/`, `/dashboard`, `/viewer`, `/review`; unknown → `/` |
| `pinia` ^4 | Stores: `bot` (run control + 2 s polling), `dashboard`, `review`, `viewer` |
| `leaflet` ^1.9 | The tile map viewer (`TileMapView`, terrain tiles streamed from the cache) |
| `reka-ui` ^2 | Headless components (Select, …) behind the shadcn-vue style |
| `tailwindcss` ^4 + `@tailwindcss/vite` | Styling |
| `@vueuse/core` ^14 | Composition utilities |
| `@lucide/vue` | Icons |
| `vue-sonner` ^2 | Toasts (success/error feedback) |
| `class-variance-authority`, `clsx`, `tailwind-merge` | Component variant styling |
| `tw-animate-css` | Animation utilities |

## Frontend dev dependencies

`vite` ^8 (+ `@vitejs/plugin-vue`, devtools) — build/dev server; `typescript` ~6 + `vue-tsc` — type checking; `vitest` ^5 + `@vue/test-utils` + `jsdom` — unit tests; `eslint` ^10 + `oxlint` + `prettier` — lint/format; `shadcn-vue` — component scaffolding; `npm-run-all2` — script orchestration (`run-p`, `run-s`); `jiti` — config loading; `@types/*` for node/leaflet/jsdom.

## External data sources (offline only)

| Source | Accessed by | What it provides |
| --- | --- | --- |
| Dofus client install (`Content/` Unity bundles) | `.NET map-extractor` inside the data-job Docker image | `map_resources.sqlite`: maps, interactions, resources, i18n, sub-area counts |
| dofus-maps.com | `backend/scripts/fetch_dofus_maps.py` (data-job step 2) | `dofus_maps_harvest.json`, `dofus_maps_resources.json`, `dofus_maps_worldmaps.json`, `dofus_maps_tiles.json` + marker icons |

The running studio **never** contacts either source — it only reads the cached files in `data/`.

## Internal seams (no third-party dependency)

- `application/ports.py` defines the boundaries (`StudioStore`, `DofusMaps`, `ResourceStore`, `HarvestClient`, `MoveClient`, `SmokeClient`, `LoggerLike`); infrastructure adapters satisfy them structurally, and `bootstrap.py` is the only module that instantiates concretes. Tests inject fakes through the same seams.
- Run control uses stdlib `threading` (lock + event + daemon worker); delays use `random` + `time.sleep`, both injectable in tests.
