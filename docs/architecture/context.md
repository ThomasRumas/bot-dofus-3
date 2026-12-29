# bot-dofus-3 — System context (C4 level 1)

**Scope:** the whole system and everything outside it that it talks to. Internal structure is out of scope — see [containers](containers.md) and [backend components](components-backend.md). **Reader:** everyone (onboarding, review). **Last verified:** 2026-12-29.

`bot-dofus-3` automates harvesting on Dofus 3 using only **computer vision and desktop automation**: it drives the game the way a human would — screen capture, mouse, keyboard — without hooking into the client or using any game private API. The operator runs the studio locally, positions their character on the target map, and drives harvest runs from the browser.

```mermaid
flowchart TB
    op([Operator<br/>Dofus player])

    subgraph sys["bot-dofus-3 (this repo)"]
        studio["Studio<br/>harvest bot + GFX mapping admin"]
    end

    dofus["Dofus 3 client<br/>Unity game, desktop app"]
    tess["Tesseract OCR<br/>system binary, fra language"]
    install["Dofus client install<br/>Content/ Unity bundles"]
    dm["dofus-maps.com<br/>harvest data website"]

    op -->|"drives in browser, localhost:8000"| studio
    studio <-->|"mouse/keyboard input + window screenshots"| dofus
    studio -->|"tooltip OCR (subprocess)"| tess
    studio -.->|"offline data job reads"| install
    studio -.->|"offline data job fetches, HTTPS"| dm
```

## Elements

| Element | Kind | Responsibility | Technology |
| --- | --- | --- | --- |
| Operator | Person | Positions the character on the target map, starts/stops runs, validates gfx → resource associations in the studio | Browser |
| Studio | System (this repo) | Drives harvest runs (single-map or path), serves the admin studio (dashboard, review, viewer) and the run-control API | Python 3.14, FastAPI, Vue SPA |
| Dofus 3 client | External system | The game itself: renders the map and tooltips, receives clicks and movement hotkeys | Unity desktop app |
| Tesseract OCR | External tool | Reads the hover tooltip text from an isolated image crop | System binary, `fra` traineddata |
| Dofus client install | External data source | `Content/` bundles the offline data job extracts game data from | Unity asset bundles |
| dofus-maps.com | External data source | Harvest positions, resource list, world metadata, map tiles | Cached as JSON by the data job |

## Interactions

- **Operator → Studio**: HTTP on localhost only (`127.0.0.1:8000`), synchronous. No remote access, no authentication.
- **Studio ↔ Dofus client**: the only channel is the OS desktop — screenshots of the window region (reading) and `pyautogui` mouse/keyboard events (writing), plus window focus (AppleScript on macOS, `SetForegroundWindow` on Windows). Synchronous; **one run at a time** (one physical client).
- **Studio → Tesseract**: one subprocess call per tooltip crop, synchronous.
- **Studio ↔ install / dofus-maps.com**: only the **offline Docker data job** (`docker/run-data-job.sh`) touches them; the running studio never contacts either. Batch, not interactive.

## Notes

- No game private API is used anywhere: everything the bot knows comes from the screen (OCR, grid geometry) or from the locally extracted database.
- Windows focus is a planned extension point, not implemented (`infrastructure/focus.py` raises `NotImplementedError`); the bot currently targets macOS.
- Combat pause exists as a seam (`HarvestRunner._pause_on_combat`) but the detector is **currently unwired** (see the shortcut comment in `bootstrap.py`), so a fight does not pause the bot today.
