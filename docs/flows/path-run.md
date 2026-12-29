# Path run: route generation and autonomous multi-map harvest

**Trigger:** the operator picks a zone + resources and clicks **Generate**, then **Start** (bot screen). **Outcome:** an ordered route over the maps holding the selected resources, then one autonomous run: harvest each map, move to the next with a cardinal hotkey. **Reader:** developers changing routing or the path run. **Last verified:** 2026-12-28.

Two scenarios share this doc: **route generation** (`POST /api/path`, pure computation, no desktop IO) and the **path run** (`POST /api/bot/runs` in path mode, which reuses the single-run machinery from [harvest-run](harvest-run.md) and one `HarvestRunner` per map).

The launch asserts the character is **already on the first step** — the runner never navigates to the first map; it only replays the steps between them.

## Scenario A — route generation

```mermaid
sequenceDiagram
    autonumber
    actor U as Operator
    participant V as BotView (SPA)
    participant A as Studio API
    participant R as generate_route (pathing)
    participant S as StudioStore (SQLite)
    participant M as DofusMapsLoader (JSON cache)

    U->>V: pick zone + resources, Generate
    V->>A: POST /api/path {world, item_ids}
    A->>R: generate_route(store, maps, world, item_ids)
    R->>M: harvest(world) — positions of the selected resources
    R->>S: world_maps(world), scroll_actions()
    Note over R: positions → maps (lowest id at duplicates)<br/>targets grouped by connected component<br/>≤30 steps in one component: cover all,<br/>else best component's ≤30 highest-value maps<br/>median start · nearest neighbour · 2-opt · walk
    alt no selected resource has a position
        A-->>V: 422 NoHarvestPositions
    else
        A-->>V: 200 PathRoute {maps: [PathStep…], step_count, map_count, resource_count}
    end
    Note over V: preview tiles — Start unlocks
```

### Steps

1. **Request** — `POST /api/path` (`backend/src/bot_dofus_3/presentation/http/routes/path.py:13`), body `PathRequest {world, item_ids}` (`schemas.py:225`); an empty selection is a 422 (`min_length=1`). The one domain failure translates once at the boundary to 422 (`app.py`); the frontend surfaces its `detail` verbatim.
2. **Positions → maps** — `generate_route` (`application/pathing.py`) reads the selected resources' harvest positions from the dofus-maps cache, resolves each to a map (`map_information`, lowest map id at duplicate coordinates) and sums each map's **node value** (Σ dofus-maps `count` of the selected rows). No position at all → `NoHarvestPositions`.
3. **Selection** — the adjacency graph comes from `map_scroll_action` (edge flags + target map ids); targets are grouped into connected components (deterministic BFS). A selection of ≤`MAX_ROUTE_STEPS = 30` maps inside one component is covered in full; a larger or disconnected selection keeps one component's ≤30 maps maximizing node value (ties: shorter walk, then lowest map ids — boundary ties refined by walk-shortening swaps). The route **always answers** while the zone holds a selected resource: transit maps are not capped.
4. **Walk** — deterministic heuristic: graph-median start, nearest-neighbour order, 2-opt improvement, then the walk itself via parent trees (revisits allowed — inherent to hop-minimizing walks).
5. **Response** — `PathRoute {maps: [PathStep], step_count, map_count, resource_count}`: `step_count` the distinct harvest waypoints (the ≤30 cap; walk pass-throughs/revisits excluded), `map_count` every route entry, `resource_count` the harvest nodes over the covered maps; each `PathStep` carries `map_id`, `world_map`, `pos_x/y`, the `item_ids` the map holds, `is_waypoint` (planned stop vs walk pass-through — feature 022) and `direction` — the move to the **next** map, `null` on the last. The path is ephemeral: generated for preview, sent back with the launch, not persisted.

## Scenario B — the path run

```mermaid
sequenceDiagram
    autonumber
    actor U as Operator
    participant V as BotView (SPA)
    participant A as Studio API
    participant C as HarvestRunController
    participant W as Worker thread
    participant P as PathRunner
    participant R as HarvestRunner (per map)
    participant G as Dofus client

    U->>V: Start
    V->>A: POST /api/bot/runs {path, item_ids}
    alt a run is already active
        A-->>V: 409 RunAlreadyActive
    else
        A->>C: start_path(steps, item_ids)
        C->>W: spawn daemon worker
        A-->>V: 200 RunInfo {running, map_index: 1, map_count}
        loop each step, in order
            W->>P: run (stop check first)
            P->>C: on_progress(index, step)
            Note over C: snapshot: map_id, map_index,<br/>current map_x/map_y
            P->>R: build per map: focus → window → DB → grid → OCR
            R->>G: discovery + harvest pass (see harvest-loop)
            R-->>P: {available, harvested, rounds}
            opt not the last step
                P->>G: move(direction) — one cardinal hotkey
                Note over P: random 3–10 s delay,<br/>not interruptible
            end
        end
        W->>C: aggregate result → completed / stopped / error
    end
    loop every 2 s while active
        V->>A: GET /api/bot/runs/current
        A-->>V: RunInfo (progress per map)
    end
```

### Steps

1. **Request** — `POST /api/bot/runs` with `PathRunStartRequest {path, item_ids}` (`schemas.py`): non-empty path with ≤30 **planned waypoints** (feature 022: the cap counts `is_waypoint` harvest entries — walk pass-throughs of dropped selected maps are bonus harvest, not planned stops; hand-crafted paths without the flag default to waypoint), `extra="forbid"` (mixing with the single-map body or unknown fields is a 422). `to_domain()` maps wire steps to `PathRunStep`; per-step `item_ids` stay on the wire only (preview) — the runner harvests the launch's **global** selection at every visited map, bonus included.
2. **Guard + snapshot** — `HarvestRunController.start_path` (`application/runs.py:113`): same 409 guard and worker machinery as single-map, plus progress fields (`map_id`, `map_index` 1-based, `map_count`). An unwired path factory raises `ValueError` → run state `error`.
3. **Per-map harvest** — `PathRunner.run` (`application/path_run.py:115`): at each step, report progress, then build a fresh `HarvestRunner` via `build_harvest_runner` (`bootstrap.py:103` — focus, window, grid, OCR per map) and run its discovery-and-harvest pass narrowed to the step's `world_map` (`HarvestConfig.world_map` disambiguates coordinates shared by several worlds). Totals aggregate across maps.
4. **Map transition** — after each map but the last: stop check, then `direction` is required (missing → `InvalidPathStep` → run `error`), then `DofusClient.move(direction)` sends the one cardinal hotkey, then a random 3–10 s delay. **The delay is not interruptible**: a stop request takes effect after it, breaking before the next map's harvest.
5. **Stop / completion** — identical cooperative machinery to [harvest-run](harvest-run.md): `stop()` sets the event (409 when nothing is active), the runner ends at its next checkpoint, the final snapshot keeps the progress it reached (`replace`, `runs.py:183`).

## Errors and edge cases

- **Generation 422** — `NoHarvestPositions` is the only rejection left (feature 021): the message carries the full explanation; the BotView shows it verbatim. Over-cap and disconnected selections always answer with the best component's ≤30-step route.
- **Start while active** → 409; **stop with no run** → 409; the frontend refreshes the real run state on either.
- **Window not found mid-run** → the per-map factory raises; the worker records run state `error` with the message.
- **Blind replay** — the runner replays exactly the generated directions; it does not verify the character arrived on the next map. A missed transition desyncs the rest of the path (known limitation of the replay design).
