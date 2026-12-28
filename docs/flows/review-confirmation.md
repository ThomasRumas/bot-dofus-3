# Review: confirming a cell's gfx → resource association

**Trigger:** the operator selects a resource → region → map on the Review screen, picks a cell and confirms it. **Outcome:** the cell's interactive graphic is validated **globally** for that resource (`gfx_id → RESOURCE_ID`), the resolution pipeline rebuilds, and the bot's targeting improves. **Reader:** developers changing the review workflow or the resolution pipeline. **Last verified:** 2026-12-28.

Confirming a cell is **not** a per-cell decision: one graphic can cover several resources (a tree graphic spans Frêne/Châtaignier/Noyer), so the confirmation validates the graphic for the selected resource everywhere. See [studio](../studio.md) for the confidence tiers and data model.

```mermaid
sequenceDiagram
    autonumber
    actor U as Operator
    participant V as ReviewView (SPA)
    participant A as Studio API
    participant UC as associate_cell (use case)
    participant S as SqliteStudioStore
    participant DB as map_resources.sqlite

    U->>V: pick resource → region → map, select a cell, Confirm
    V->>A: POST /api/review/maps/{map_id}/cells/{cell_id}/associate {item_id}
    A->>UC: associate_cell(store, map_id, cell_id, item_id)
    UC->>S: cell_gfx(map_id, cell_id)
    S->>DB: SELECT gfx_id FROM interactions
    alt the cell holds no interactive gfx
        UC-->>A: CellGfxNotFound
        A-->>V: 400 {detail}
    else
        UC->>S: validate_association(gfx_id, item_id, notes, confidence=1.0)
        S->>DB: upsert gfx_manual_associations (VALIDATED)<br/>+ gfx_mapping_history row<br/>+ sync hand labels (one session)
        S->>DB: rebuild: build_observations → score_all
        Note over S,DB: gfx_resource_mapping rewritten:<br/>tier-weighted status + confidence<br/>(REJECTED excluded, AMBIGUOUS forced)
        S->>DB: superseded items for this gfx
        S-->>UC: {old, new, superseded}
        UC-->>A: AssociateResult
        A-->>V: 200 {old, new, superseded}
        V->>A: GET /api/review/maps/{map_id}/cells (reload)
        A-->>V: grid — the cell now shows verified (green)
    end
```

## Steps

1. **Request** — `POST /api/review/maps/{map_id}/cells/{cell_id}/associate` (`backend/src/bot_dofus_3/presentation/http/routes/review.py:48`), body `CellAssociateRequest {item_id, notes?}`. The frontend sends `item_id` only (`frontend/src/services/studio/studio.ts:213`).
2. **Cell → gfx** — `associate_cell` (`application/studio.py:112`) reads the cell's interactive graphic (`interactions.gfx_id`); a cell with no gfx raises `CellGfxNotFound` → 400 (`app.py`). Domain errors are raised in the use case, never as HTTP errors.
3. **Manual decision** — `SqliteStudioStore.validate_association` (`infrastructure/studio_store.py:189`), idempotent upsert in one session: `gfx_manual_associations` (decision `VALIDATED`), an append-only `gfx_mapping_history` row (old → `CONFIRMED`), and the legacy hand-label channel kept in sync so exact evidence survives rebuilds.
4. **Rebuild + re-score** — `_rebuild` (`studio_store.py:282`): `build_observations` (client data + dofus-maps cache + manual evidence) then `score_all` (`infrastructure/confidence.py:86`) rewrites `gfx_resource_mapping` for every gfx: weighted tiers T1–T5, `confidence = score / (score + 5)`, status from the highest tier present; manual `REJECTED` removes an item, manual `AMBIGUOUS` forces the status. Bot and studio read the same table.
5. **Response + reload** — `{old, new, superseded}` (what the gfx mapped to before, after, and which guesses the decision superseded); the view toasts, clears the selection and reloads the grid so the confirmed cell turns green (verified).

## Effect on the bot

The harvest run targets cells from `cell_overrides` (runtime confirmations) and `PROBABLE`/`CONFIRMED` gfx mappings only — weak associations (`CANDIDATE`/`AMBIGUOUS`/`EXCEPTION`) are never auto-targeted. So a human confirmation here directly widens what future runs harvest, and runtime OCR confirmations (`cell_overrides`, T1) feed back into the same scored table.

## Notes

- The review HTTP router exposes only **associate**; `reject_association`, `mark_ambiguous`, `remove_association` and `bulk_validate` exist as use cases/store methods (`application/studio.py`, `infrastructure/studio_store.py`) without a route — decisions today arrive through cell confirmation and the runtime loop.
- Every decision rebuilds the whole mapping (`score_all` over all observed gfxs): correctness over speed, at studio scale this is fine.
