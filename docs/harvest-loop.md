# Harvest loop: discovery pass with per-session memory

**Scope:** what one `HarvestRunner.run()` does on a map. **Reader:** developers changing the harvest loop. **Last verified:** 2026-12-29.

The harvest loop makes **one discovery-and-harvest pass over every interactive cell the database lists for the map** — no screen scanning, no wandering. Each cell is visited at most once per session; the OCR reading of every cell is written back to the database, so the loop self-corrects weak mappings and learns resources the database never mapped.

> The loop used to sweep one resource at a time and then move to the next. That
> per-resource sweep still exists — `HarvestRunner.sweep_resource()` — but it is no
> longer the engine of `run()` (see *Alternative* below). The run lifecycle around
> the loop (start/stop/monitoring) is documented in
> [flows/harvest-run](flows/harvest-run.md).

## Behaviour (`backend/src/bot_dofus_3/application/harvest.py`)

- **Target cells** come from the DB, not the screen: `ResourceDatabase.get_map_resources(map_x, map_y, world_map)` returns the map's interactive cells (`cell_id`, `map_id`, `gfx_id`), grouped per cell. The isometric grid mapper (`domain/grid.py`) turns each `cell_id` into a window pixel — resolution-independent (full math: [grid ↔ pixel mapping](grid-pixel-mapping.md)).
- **Classification names**: the normalised FR/EN names of the resources the map holds (`get_resource_summary`) — the harvest signal.
- Per cell, in order:
  1. **cooperative stop check** — a requested stop ends the run at this checkpoint;
  2. **combat pause check** — a seam (`_pause_on_combat`); the detector is currently **unwired** (see the shortcut comment in `bootstrap.py`), so this never pauses today;
  3. **hover + read** — hover the cell pixel, wait `hover_wait` (0.4 s) for the tooltip, capture the window, OCR the tooltip box nearest the hover point, normalise the text;
  4. **record the discovery whatever the verdict** — `_record_discovery` writes `cell_overrides` for every entry not yet runtime-verified: a `PROBABLE`/`CONFIRMED` gfx mapping is trusted as-is, weak associations are OCR-resolved by name, so a noisy reading cannot override solid evidence;
  5. **harvest gate** — the tooltip classifies `available` **and** the cell's resolved resource intersects `config.item_ids` (every discovered resource when `item_ids` is null) → click (mouseDown, ~50 ms hold, mouseUp), random wait (`timeout`, default 5–10 s), memory `collected`; otherwise memory `skipped`. A depleted, garbled or unclassified tooltip is never clicked.
- **Per-session memory** — `cell_id → collected | skipped`, in-process only, never persisted: a visited cell is never revisited, whatever runs next in this session.
- **Result**: `{available, harvested, rounds}` — `rounds` counts the cells scanned (`max_rounds` caps them); invariant `available == harvested` (a cell is only counted available when it is harvested).
- **Multi-map**: a path run composes one `HarvestRunner` per map plus cardinal hotkey moves between them — see [flows/path-run](flows/path-run.md).

## Flow

```mermaid
flowchart TD
    A[Bot on map x,y] --> B[Load the map's interactive cells<br/>+ resource names from the DB]
    B --> C[Visit each cell once, sorted]
    C --> D{Stop requested?}
    D -- yes --> Z[End run: stopped + partial result]
    D -- no --> E{Cell already visited<br/>this session?}
    E -- yes --> F[log: will not go on it again]
    E -- no --> G[Hover + wait + capture + OCR tooltip<br/>near the hover point]
    G --> H[Record discovery to DB<br/>cell_overrides — unless already verified]
    H --> I{Classify tooltip}
    I -- available AND resource selected --> J[Click / harvest<br/>memory: collected<br/>random 5–10 s wait]
    I -- depleted / garbled / not selected --> K[memory: skipped]
    J --> L[next cell]
    K --> L
    F --> L
    L --> M{More cells?}
    M -- yes --> D
    M -- no --> N[Map cleaned up<br/>return available, harvested, rounds]
```

## Alternative: the per-resource sweep

`sweep_resource(item_id, include_weak=False)` visits every cell the DB lists for **one** resource, one visit per cell, same session memory and harvest gate; `include_weak=True` also visits cells listed at any resolution status (weak associations included — you asked for it). It stays the targeted per-resource API; `run()` does not route through it.
