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
    Note over R: positions → maps (lowest id at duplicates)<br/>BFS per target: connectivity + distances<br/>median start · nearest neighbour · 2-opt · walk
    alt no selected resource has a position
        A-->>V: 422 NoHarvestPositions
    else targets disconnected in the world graph
        A-->>V: 422 UnreachableMaps
    else route longer than 50 maps
        A-->>V: 422 RouteTooLong
    else
        A-->>V: 200 PathRoute {maps: [PathStep…], map_count}
    end
    Note over V: preview tiles; Start unlocks
```

### Steps

1. **Request** — `POST /api/path` (`backend/src/bot_dofus_3/presentation/http/routes/path.py:13`), body `PathRequest {world, item_ids}` (`schemas.py:225`); an empty selection is a 422 (`min_length=1`). The three domain failures translate once at the boundary to 422 (`app.py`); the frontend surfaces their `detail` verbatim.
2. **Positions → maps** — `generate_route` (`application/pathing.py:49`) reads the selected resources' harvest positions from the dofus-maps cache and resolves each to a map (`map_information`), lowest map id at duplicate coordinates. No position at all → `NoHarvestPositions`.
3. **Connectivity** — the adjacency graph comes from `map_scroll_action` (edge flags + target map ids). One deterministic BFS from the first target proves every target is reachable, else `UnreachableMaps`; one BFS per target then gives distances + parent trees.
4. **Walk** — deterministic heuristic: graph-median start, nearest-neighbour order, 2-opt improvement, then the walk itself via parent trees (revisits allowed — inherent to hop-minimizing walks). Over `MAX_ROUTE_MAPS = 50` entries (transit maps included) → `RouteTooLong`, checked twice (targets and final walk).
5. **Response** — `PathRoute {maps: [PathStep], map_count}`; each `PathStep` carries `map_id`, `world_map`, `pos_x/y`, the `item_ids` the map holds, and `direction` — the move to the **next** map, `null` on the last. The path is ephemeral: generated for preview, sent back with the launch, not persisted.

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

1. **Request** — `POST /api/bot/runs` with `PathRunStartRequest {path, item_ids}` (`schemas.py:252`): 1..50 steps, `extra="forbid"` (mixing with the single-map body or unknown fields is a 422). `to_domain()` maps wire steps to `PathRunStep`; per-step `item_ids` stay on the wire only (preview) — the runner harvests the launch's **global** selection.
2. **Guard + snapshot** — `HarvestRunController.start_path` (`application/runs.py:113`): same 409 guard and worker machinery as single-map, plus progress fields (`map_id`, `map_index` 1-based, `map_count`). An unwired path factory raises `ValueError` → run state `error`.
3. **Per-map harvest** — `PathRunner.run` (`application/path_run.py:115`): at each step, report progress, then build a fresh `HarvestRunner` via `build_harvest_runner` (`bootstrap.py:103` — focus, window, grid, OCR per map) and run its discovery-and-harvest pass narrowed to the step's `world_map` (`HarvestConfig.world_map` disambiguates coordinates shared by several worlds). Totals aggregate across maps.
4. **Map transition** — after each map but the last: stop check, then `direction` is required (missing → `InvalidPathStep` → run `error`), then `DofusClient.move(direction)` sends the one cardinal hotkey, then a random 3–10 s delay. **The delay is not interruptible**: a stop request takes effect after it, breaking before the next map's harvest.
5. **Stop / completion** — identical cooperative machinery to [harvest-run](harvest-run.md): `stop()` sets the event (409 when nothing is active), the runner ends at its next checkpoint, the final snapshot keeps the progress it reached (`replace`, `runs.py:183`).

## Errors and edge cases

- **Generation 422s** — `NoHarvestPositions` / `UnreachableMaps` / `RouteTooLong`: the message carries the full explanation; the BotView shows it verbatim.
- **Start while active** → 409; **stop with no run** → 409; the frontend refreshes the real run state on either.
- **Window not found mid-run** → the per-map factory raises; the worker records run state `error` with the message.
- **Blind replay** — the runner replays exactly the generated directions; it does not verify the character arrived on the next map. A missed transition desyncs the rest of the path (known limitation of the replay design).
