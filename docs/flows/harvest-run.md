# Harvest run: start, monitor, stop (single-map)

**Trigger:** the operator clicks **Start** in the bot screen (or `POST /api/bot/runs` with a single-map body). **Outcome:** one harvest run over the map's interactive cells, monitored by polling, stopped cooperatively. **Reader:** developers changing the run lifecycle. **Last verified:** 2026-12-29.

A run is driven end-to-end by the API: there is no CLI for the bot. The controller guarantees **one run at a time** (the physical client cannot do two) and a **cooperative stop** — the runner ends at its next checkpoint, never mid-cell.

```mermaid
sequenceDiagram
    autonumber
    actor U as Operator
    participant V as BotView (SPA)
    participant A as Studio API
    participant C as HarvestRunController
    participant W as Worker thread
    participant R as HarvestRunner
    participant G as Dofus client

    U->>V: select resources, Start
    V->>A: POST /api/bot/runs {map_x, map_y, item_ids}
    alt a run is already active
        A-->>V: 409 RunAlreadyActive
    else
        A->>C: start(map_x, map_y, item_ids)
        C->>W: spawn daemon worker
        A-->>V: 200 RunInfo {state: running}
        W->>R: build via factory: focus → window → DB → grid → OCR
        loop each interactive cell, once per session
            R->>G: hover cell pixel
            R->>G: capture window
            R->>R: OCR tooltip, classify, record discovery
            opt available AND resource selected
                R->>G: click (harvest), random 5–10 s wait
            end
        end
        W->>C: {available, harvested, rounds}
    end
    loop every 2 s while the run is active
        V->>A: GET /api/bot/runs/current
        A-->>V: RunInfo snapshot
    end
    U->>V: Stop
    V->>A: POST /api/bot/runs/stop
    A->>C: stop() — set the stop event
    Note over C: state → stopping
    Note over R: the runner ends at its next<br/>cell checkpoint, not mid-cell
    W->>C: state stopped + partial result
```

## Steps

1. **Start** — `POST /api/bot/runs` (`backend/src/bot_dofus_3/presentation/http/routes/bot.py:18`). The body is a union: `HarvestRunStartRequest` (`{map_x, map_y, item_ids?}`, `schemas.py:182`) or `PathRunStartRequest` (`{path, item_ids?}`, `schemas.py:252`); both are `extra="forbid"`, so mixing modes or unknown fields is a 422, never a silent pick. This doc covers the single-map branch.
2. **Guard + snapshot** — `HarvestRunController.start` (`application/runs.py:87`): under a lock, `running`/`stopping` raises `RunAlreadyActive` → 409 (`presentation/http/app.py:85`). Otherwise the stop event is cleared, the state becomes `running`, and a daemon worker is spawned. The 200 response is the start snapshot — the worker may already have finished.
3. **Desktop wiring** — the worker calls the injected factory `build_harvest_runner` (`bootstrap.py:103`): platform focus (AppleScript on macOS, `SetForegroundWindow` on Windows), Dofus window discovery, then `DofusClient` + `capture_window` + `ResourceDatabase` + `DofusGridMapper` + `ocr_tooltip`. A failure here (e.g. window not found) becomes run state `error`.
4. **The cell loop** — `HarvestRunner.run()` (`application/harvest.py:329`): full behaviour and flow diagram in [harvest-loop](../harvest-loop.md). Per cell: stop check → hover/capture/OCR (`_hover`, `harvest.py:135`) → record discovery (`_record_discovery`, `harvest.py:163`) → click when available and selected (`infrastructure/client.py:48`, mouseDown + ~50 ms hold + mouseUp) → random wait (`HarvestConfig.timeout`, default 5–10 s).
5. **Monitoring** — the frontend polls `GET /api/bot/runs/current` every 2 s while the state is `running`/`stopping` (`frontend/src/stores/bot/bot.ts:19`, `BOT_POLL_MS`); polling stops on terminal states and on view unmount. `RunInfo` carries `state`, map coordinates, `result` (`{available, harvested, rounds}`), `error`, and path progress (`map_id`, `map_index`, `map_count`).
6. **Cooperative stop** — `POST /api/bot/runs/stop` (`routes/bot.py:38`) → `HarvestRunController.stop` (`runs.py:169`): no active run raises `NoActiveRun` → 409; otherwise the stop event is set and the state becomes `stopping`. The runner observes it at its next cell checkpoint and ends `stopped` carrying its partial result.
7. **Completion** — the worker body `_execute` (`runs.py:183`) records the outcome: `stopped` if the stop event is set, else `completed`; an exception becomes `error` with the message (never a crash, never a bare swallow).

## Errors and edge cases

- **Start while active** → 409 `RunAlreadyActive`; the frontend refreshes the current run so the operator sees the server's real state.
- **Stop with no active run** → 409 `NoActiveRun`.
- **Window not found / focus failure** → run state `error` with the message; the run can be restarted.
- **Server goes away mid-run** → the polling loop stops and surfaces the error once (toast).
- **Combat** → the pause seam exists but the detector is currently unwired (`bootstrap.py` shortcut comment): a fight does not pause the run today.
