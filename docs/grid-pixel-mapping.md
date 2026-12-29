# Grid ↔ pixel mapping

**Scope:** how a Dofus map cell (`cell_id`) becomes a window pixel and back — the staggered isometric grid, the viewport fit, both formulas with a worked example, the window → screen chain, and the limits. **Reader:** developers changing the harvest loop, the review grid, or window geometry. **Last verified:** 2026-12-29.

The Dofus 3 playable map is a **staggered isometric grid of 560 cells** (`cell_id` 0..559): 14 columns × 40 half-rows, where odd half-rows are shifted right by half a cell width. `DofusGridMapper` (`backend/src/bot_dofus_3/domain/grid.py`) converts cells ↔ window pixels for **any window size**, by fitting the native playable aspect ratio (1270 × 876) inside the usable viewport (window minus UI chrome). Pure math, no IO — the frontend review grid (`frontend/src/components/review/review-grid.utils.ts`) mirrors the same formulas at native resolution.

## Coordinate spaces

```mermaid
flowchart LR
    cell["cell_id<br/>0..559"] -->|"DofusGridMapper.cell_to_pixel<br/>normalized (u, v)"| win["window pixel<br/>origin = window top-left"]
    win -->|"Window.to_screen<br/>+ (left, top)"| screen["screen pixel<br/>pyautogui hover / click"]
    screen -.->|"capture_window crops<br/>at (left, top, w, h)"| win
```

- **Window pixel**: `(0, 0)` is the Dofus window's top-left corner (title bar included). `capture_window` screenshots exactly that region, so OCR and the grid mapper share this space.
- **Screen pixel**: absolute desktop coordinates = window pixel + `(window.left, window.top)`. `DofusClient.click` / `hover` convert through `Window.to_screen` (`backend/src/bot_dofus_3/domain/window.py`).

## The grid

- `cell_id = row × 14 + col`, with `row ∈ 0..39` and `col ∈ 0..13`.
- Rows are **half-rows**: 40 half-rows = 20 isometric rows. Odd rows are staggered right by half a cell (`stagger = row % 2`).
- A cell's center in **normalized units** (fraction of the playable rectangle):
  - `u = (col + 0.5 + 0.5 × stagger) / 14.5` — 14 columns plus 0.5 for the stagger allowance;
  - `v = (row + 1) / 41` — half-row centers sit at `(row + 1) / 2` cell units, and `41 = 2 × 20.5`.

## Viewport fit (`ViewportConfig`)

Given a window `width × height` and UI-chrome ratios (defaults: `title_bar_ratio = 0.02` top, `bottom_hud_ratio = 0.13` bottom):

- Usable area: `w_avail = width`, `h_avail = height × (1 − 0.02 − 0.13)`, top inset `y_avail = height × 0.02`.
- Fit the native aspect `R = 1270 / 876 ≈ 1.4498` inside `w_avail × h_avail`:
  - `w_avail / h_avail > R` (window wider than native) → **pillarbox**: `h_map = h_avail`, `w_map = h_avail × R`, centered horizontally;
  - otherwise → **letterbox**: `w_map = w_avail`, `h_map = w_avail / R`, centered vertically.
- Result: the playable rectangle `(x0, y0, w_map, h_map)` and the cell size `_w_cell = w_map / 14.5`, `_h_cell = h_map / 20.5`.
- The mapper assumes the **default 100% in-game camera zoom**.

## Cell → pixel (forward)

`cell_to_pixel(cell_id)` raises `ValueError` outside `0..559`, otherwise:

```text
row, col = divmod(cell_id, 14)
stagger  = row % 2
u = (col + 0.5 + 0.5 × stagger) / 14.5
v = (row + 1) / 41
(x, y) = (x0 + u × w_map, y0 + v × h_map)
```

The runner truncates the floats with `int()` before hovering/clicking.

## Pixel → cell (inverse)

`pixel_to_cell(x, y)` returns the containing cell id, or `None`:

1. Outside `(x0 .. x0 + w_map, y0 .. y0 + h_map)` → `None`.
2. Convert to cell units: `g_x = (x − x0) / _w_cell`, `g_y = (y − y0) / _h_cell`.
3. Approximate row: `row_approx = round(2 × g_y − 1)`; test rows `row_approx − 1 .. row_approx + 1` (clamped to `0..39`).
4. Per row: `col = round(g_x − 0.5 − 0.5 × stagger)`; skip if outside `0..13`.
5. Keep the candidate with the smallest **diamond (Manhattan) distance** `|g_x − c_x| + |g_y − c_y|` among those `≤ 0.5` — a diamond is the shape of one isometric cell. No candidate → `None`.

## Worked example — a 1920×1080 window

| Step | Value |
| --- | --- |
| Usable area | `w_avail = 1920`, `h_avail = 1080 × 0.85 = 918`, `y_avail = 21.6` |
| Fit | `1920 / 918 = 2.09 > 1.4498` → pillarbox |
| Playable rectangle | `h_map = 918`, `w_map = 918 × 1.4498 ≈ 1330.9`, `x0 = (1920 − 1330.9) / 2 ≈ 294.6`, `y0 = 21.6` |
| Cell size | `_w_cell ≈ 91.8`, `_h_cell ≈ 44.8` |

| Cell | row, col, stagger | u, v | Window pixel (float) | After `int()` |
| --- | --- | --- | --- | --- |
| 0 | 0, 0, 0 | 0.0345, 0.0244 | (340.4, 44.0) | (340, 43) |
| 1 | 0, 1, 0 | 0.1034, 0.0244 | (432.2, 44.0) | (432, 43) |
| 14 | 1, 0, 1 | 0.0690, 0.0488 | (386.3, 66.4) | (386, 66) |

Cell 14 (odd row) sits horizontally exactly between cells 0 and 1 — the stagger. Note `int()` **truncates**: 43.99 becomes 43.

## Frontend mirror

`gridCellCenter` in `frontend/src/components/review/review-grid.utils.ts` applies the same normalized formulas at native resolution (`GRID_W = 1270`, `GRID_H = 876`, no viewport fit): `[((col + 0.5 + 0.5 × stagger) / 14.5) × 1270, ((row + 1) / 41) × 876]`. The review grid is how a human verifies the cells the bot clicks — change the grid math in one place, change it in both.

## Limits

- **100% zoom**: the mapper assumes the default in-game camera zoom; a zoomed view shifts every cell.
- **Fixed chrome ratios**: the 2% title bar / 13% bottom HUD are `ViewportConfig` defaults — recalibrate them if the client's UI chrome changes.
- **Windows DPI scaling**: window geometry (pygetwindow) and pyautogui events share the same coordinate space, so they stay consistent with each other, but under display scaling one pixel is not one physical pixel.
- **Edge rounding**: a point inside a cell's diamond maps to that cell; points farther than 0.5 cell units from every center (the gaps between four cells) return `None`.