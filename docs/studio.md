# GFX Mapping Administration Studio

A local web tool for **human-assisted** identification of Dofus `GFX_ID → RESOURCE_ID`
associations. It reuses the existing resolution pipeline (`services/gfx_resolution.py`) —
it does not duplicate the mapping system — and adds a manual-validation layer on top:
administrator decisions become first-class evidence that the pipeline incorporates on
every rebuild.

## Run it

```bash
uv run python -m bot_dofus_3.studio          # http://127.0.0.1:8000
```

Options: `--db`, `--sprites`, `--assets-db`, `--dofus-maps`, `--dofus-resources`,
`--host`, `--port`. On startup the studio migrates the database in place (idempotent):
adds the `source` column to `gfx_resource_mapping` and creates the manual tables.

Build the asset inventory once (metadata + thumbnails from the Unity client):

```bash
uv run python scripts/build_asset_inventory.py    # needs the client Content dir (DOFUS_CONTENT)
```

## Screens

| Screen | Purpose |
| --- | --- |
| Dashboard | totals, status distribution, recent decisions |
| **GFX Mapping** (primary) | unresolved queue + workspace: sprite preview, ranked candidates, evidence, resource selector, validate/reject/ambiguous actions |
| Asset Browser | searchable inventory (Texture2D, Sprite, …) with thumbnails, grid/list views, pagination |
| Resource Browser | harvestable resources: icon, category, gfx associations, confidence |
| Conflicts | every recorded contradiction with its reason |
| Validation History | every admin decision with old → new status |
| Statistics | status/source breakdown, duplicate resource names |

Keyboard shortcuts in the GFX workspace: `j`/`k` navigate the list, `n`/`p` jump to the
next/previous unresolved gfx, `v` validate, `r` reject, `a` mark ambiguous, `/` quick
search. Filters and view preferences persist in the browser (localStorage).

## Data model

The studio writes three things, all transactional:

- `gfx_manual_associations (gfx_id, item_id, decision, confidence, notes, created_at, updated_at)`
  — decisions `VALIDATED` / `REJECTED` / `AMBIGUOUS`. Never one-to-one: a gfx may hold
  several validated resources and a resource several gfxs.
- `gfx_mapping_history` — append-only log of every decision (event, old/new status, source,
  notes, timestamp).
- `gfx_overrides` — the legacy hand-label channel, kept in sync on validate so the
  pipeline's exact-evidence path picks decisions up without changes.

On every decision the pipeline is rebuilt (`build_observations → aggregate_candidates →
resolve`, ~4 s on the full database): statistics, candidate rankings, conflicts and the
unresolved queue are recalculated globally. `resolve()` re-applies manual state:

- **VALIDATED** → the mapping becomes `CONFIRMED` with `source = 'manual'`; the primary
  association (highest confidence) drives the mapping row, all validated pairs persist.
- **REJECTED** → the candidate is excluded from the ranking.
- **AMBIGUOUS** → the status is forced to `AMBIGUOUS`, `source = 'manual'`.
- A decision contradicting the automatic resolution is recorded as a
  `manual_superseded` conflict — never silently overwritten.

Manual validation stays a separate evidence type: automatic inference (`auto`) and admin
decisions (`manual`) are distinguishable everywhere, and re-running
`scripts/build_gfx_mapping.py` preserves them.

## Asset inventory

`tools/asset-inventory` scans the client bundles and writes `data/assets/assets.sqlite`
(metadata only — binaries stay separate) plus ≤256 px thumbnails under `data/assets/thumbs`.
The client yields **Texture2D, Sprite, GameObject (prefab), Material and Mesh** assets
(~233 k); meshes/prefabs/materials are metadata only (no 3D extraction). Only textures
named with a map gfx id or a harvestable icon id get thumbnails; the rest are metadata.

### Where the harvest graphics live

A harvest node's graphic is the texture **named with its gfx id**. It is found in two
places under `Map/Textures`:

- `Map/Textures/1x/mapgfx_1x_<range>` — the node texture, named `<gfx_id>` (e.g. gfx 650
  is texture `650` inside `mapgfx_1x_600`). This is what `tools/sprite-export` extracts to
  `data/sprites/gfx/<id>.png` (full resolution, range-validated).
- `Map/Textures/Effects/mapeffects_assets_masks-<id>` — some gfx ids are **Effects masks**
  instead (e.g. gfx 206). `sprite-export` never scans these, so the studio's gfx preview
  falls back to the inventory thumbnail when no extracted sprite exists.

Coverage is limited by the client install: of the 223 harvest gfx ids, **43 have a local
texture** (24 mapgfx + 19 Effects masks); the other 180 are not in the downloaded content
(range bundles absent — the Ankama launcher's **Repair** fetches them). A gfx id that also
matches a Picto icon number is a coincidence, not the node graphic, and is ignored.

## Limits

- Mesh/3D preview, SpriteAtlas content extraction: not implemented (no such assets in the
  client scan).
- The inventory scan covers `Map/Textures`, `Map/Data`, `Picto`, `Characters/Bones`,
  `Characters/Vfx`, `Data`; extend `--dirs` for more. The client ships almost no 3D
  geometry: 6 meshes + ~2,000 prefabs/materials, all combat-effect visuals in
  `Characters/Vfx` — harvest graphics are textures, so 3D preview has nothing to show
  for resource mapping.
- Re-validating after a client update: labels are per client version, same caveat as the
  hand-label CSV flow.
