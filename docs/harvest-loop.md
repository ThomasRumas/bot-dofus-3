# Harvest loop: resource sweep with per-session memory

The harvest loop sticks to **one** resource at a time and sweeps every cell that can
hold it, instead of wandering to another resource after a couple of collects. It uses
the isometric grid mapper (`domain/grid.py`) to turn each `cell_id` into a window
pixel, hovers, OCRs the tooltip, and classifies it.

## Behaviour

- The target `resource_id` is the **first resource detected** on the map (or the one
  asked for explicitly via `sweep_resource(item_id)`).
- The DB supplies the map's `cell_id` list for that resource: runtime-confirmed cells
  first (`cell_overrides`), then gfx mappings with **PROBABLE/CONFIRMED** status from
  the global resolution (weak associations — CANDIDATE/AMBIGUOUS/EXCEPTION — are
  never auto-targeted).
- Each `cell_id` is visited **at most once per session** and remembered in a
  **per-session memory** — never persisted (no file, no database):
  - `available` → harvest (click), log *"harvest available -> clicking, will not go on
    it again"*, remember `collected`;
  - `unavailable / depleted / no tooltip` → log *"harvest not available -> will not go
    on it again"*, remember `skipped`.
- A cell already visited this session is never revisited, whatever sweep runs next.
- When a resource's area is cleaned up (all its cells visited), the bot moves on to the
  **next resource on the map**; when every listed resource is done, the map is cleaned
  up and the caller moves on to the next map.
- An explicit `sweep_resource(item_id, include_weak=True)` call also visits every cell
  the DB lists for that resource at any resolution status (weak associations included —
  you asked for it), starting from the first cell in the list.
- Association/discovery still runs on every hover: an unknown cell's resource is OCR'd,
  resolved and written to `cell_overrides`.

## Flow

```mermaid
flowchart TD
    A[Bot on map x,y] --> B[List the map's resources from the DB (sorted)]
    B --> C[sweep its cells: one visit each]
    C --> D{cell already visited<br/>this session?}
    D -- yes --> E[log: will not go on it again]
    D -- no --> F[hover + capture + OCR tooltip]
    F --> G{Classify}
    G -- available --> H[Click / harvest<br/>memory: collected]
    G -- unavailable / depleted / no tooltip --> I[memory: skipped]
    H --> J[next target cell]
    I --> J
    E --> J
    J --> K{more target cells?}
    K -- yes --> D
    K -- no --> L[area cleaned up]
    L --> M[next resource on the map]
    M --> N{more resources?}
    N -- yes --> C
    N -- no --> O[map cleaned up -> next map]
```