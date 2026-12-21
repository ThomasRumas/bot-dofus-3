# GFX Mapping Administration Studio

A local web tool for **human-assisted** identification of Dofus `GFX_ID → RESOURCE_ID`
associations. It reuses the existing resolution pipeline (`infrastructure/gfx_resolution.py`) —
it does not duplicate the mapping system — and adds a manual-validation layer on top:
administrator decisions become first-class evidence that the pipeline incorporates on
every rebuild. The studio is three screens: dashboard, review and map viewer.

## Run it

The UI is a Vue SPA (`frontend/`); in prod the studio process serves the built app
(`frontend/dist`) next to the API. Build it once, then start the studio from the repo root:

```bash
cd frontend && npm install && npm run build   # once; outputs frontend/dist
cd ..
uv run --project backend python -m bot_dofus_3.studio   # http://127.0.0.1:8000
```

Options: `--db`, `--dofus-maps`, `--dofus-resources`, `--host`, `--port`,
`--studio-dist` (where the built frontend lives; default `frontend/dist`). Deep routes
(`/viewer`, `/review`) are answered with the app shell so reloads work; unknown `/api/*`
paths stay JSON 404s. If the dist is missing, the studio logs a warning and serves the API
only. On startup the studio migrates the database in place (idempotent): adds the `source`
column to `gfx_resource_mapping` and creates the manual tables. The dofus-maps cache (4
JSONs) and the marker icons (`data/maps/icons/`) are produced by the data job
(`backend/scripts/fetch_dofus_maps.py`); the viewer streams terrain tiles on demand.

For frontend development, `npm run dev` (in `frontend/`) serves the app on :5173 with Vite
proxying `/api` and `/maps` to the studio on :8000 — start the backend in a second terminal.

## Screens

| Screen | Purpose |
| --- | --- |
| Dashboard | one row per harvest resource (the 86 Dofus Maps lists): name, level, job, icon, total, and its gfx associations with status + confidence |
| Review | resource selector → region filter → maps that reference the resource → map cell grid; clicking a cell confirms its `gfx → resource` association |
| Map viewer | dofus-maps tile viewer (Leaflet): world selector, per-resource harvest overlays, job filter, map-at lookup |

Review grid colours: green = verified cell (runtime override or globally-confirmed gfx),
yellow = mapped resource, blue = farm cell. Confirming a cell validates its interactive gfx
**globally** (`gfx_id → RESOURCE_ID`), not per cell: it writes `gfx_manual_associations` +
history, syncs `gfx_overrides`, then rebuilds the observations and re-scores every gfx.

## Confidence tiers

`infrastructure/confidence.py` is the single source of truth for gfx → resource confidence.
Evidence is ranked in descending tier order and combined with fixed weights:

| Tier | Evidence | Weight |
| --- | --- | --- |
| T1 | Bot confirmation by cells (runtime `cell_overrides`, OCR) | 4 |
| T2 | Bot global gfx association (runtime on ≥ 2 distinct maps) | 3 |
| T3 | Human validation (manual VALIDATED + hand labels) | 3 |
| T4 | Dofus Maps validation (exact per-coordinate counts) | 2 |
| T5 | Hungarian validation (count-match inference) | 1 |

`score` = weighted evidence sum; `confidence = score / (score + 5)`, capped at 1.
Status follows the highest tier present:

- manual **AMBIGUOUS** → `AMBIGUOUS`;
- T1 or T3 present → `CONFIRMED`;
- T2 or T4 present → `PROBABLE`;
- otherwise → `CANDIDATE`; no candidates → `UNKNOWN`.

A manual **REJECTED** decision removes that item from the ranking. `score_all` rewrites
`gfx_resource_mapping`, so the bot and the studio read the same table.

The data pipeline's `backend/scripts/build_gfx_mapping.py` resolves with `gfx_resolution`'s own
status rules (which also produce `EXCEPTION`); the studio re-scores with the tier scorer.
Both write `gfx_resource_mapping` and both re-apply the manual decisions.

## Data model

The studio writes three things, all transactional:

- `gfx_manual_associations (gfx_id, item_id, decision, confidence, notes, created_at, updated_at)`
  — decisions `VALIDATED` / `REJECTED` / `AMBIGUOUS`. Never one-to-one: a gfx may hold
  several validated resources and a resource several gfxs.
- `gfx_mapping_history` — append-only log of every decision (event, old/new status, source,
  notes, timestamp).
- `gfx_overrides` — the legacy hand-label channel, kept in sync on validate so the
  pipeline's exact-evidence path picks decisions up without changes.

On every decision the observations are rebuilt and every gfx is re-scored
(`build_observations → confidence.score_all`), so the dashboard, the review grid and the
ranking reflect the manual evidence immediately. Manual decisions are re-applied from
`gfx_manual_associations` on every rebuild — automatic inference (`auto`) and admin
decisions stay distinguishable, and re-running `backend/scripts/build_gfx_mapping.py` preserves
them.

## Limits

- The map viewer streams terrain tiles from dofus-maps.com; it needs network access (the
  cached JSONs + icons are local, tiles are not downloaded).
- Resource association is evidence-based: the studio validates gfx-level associations, and
  the bot's in-game OCR confirmations (`cell_overrides`) remain the authoritative per-cell
  source — a shared-graphic cell resolves the first time it is harvested.