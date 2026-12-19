# Our own Dofus database and the harvest resources

**Scope.** How `bot-dofus-3` builds its **own** SQLite database from a local Dofus 3 Unity
client (no dependency on [dofus-sqlite](https://github.com/ledouxm/dofus-sqlite)), and how a
harvestable resource ends up tied to the **cell** it sits on. Grounded in the client bundles
under `…/Ankama/Games/dofus/DofusContent/Content/` and the code in `tools/map-extractor` and
`src/bot_dofus_3/services/map_resources.py`.

**Reader.** Developers changing the extractor, the resource database, or the farm loop.

**Status of the client data.** Verified against the local client (Unity `6000.3.16f1`,
game `3.8.x`); the extraction reproduces the reference numbers of the
[dofus-sqlite](https://github.com/ledouxm/dofus-sqlite) `v6.0_3.8.4.9` release
(31,416 interactions, 15,686 maps, 254 harvestables, 4,078 sub-area counts).

---

## 1. Summary

The extractor dumps **the whole game reference data** we ship ourselves: one table per data
class of the client (`Content/Data/*.asset.bundle`), the localized strings, and the interactive
elements of every map. The whole data job runs in Docker (section 6) and writes its results to a
volume on your machine; the bot then reads them locally with `uv`. For the bot's harvest question
the answer is a chain:

```mermaid
flowchart TB
    subgraph prep["Docker data-prep job (docker/run-data-job.sh) — results on a volume, not in the image"]
        EX["map-extractor (.NET): client bundles"] --> DB["map_resources.sqlite"]
        FE["fetch_dofus_maps.py"] --> CACHE["dofus_maps_harvest.json + resources.json"]
        DB --> RES["build_gfx_mapping.py: observations → candidates → resolution"]
        CACHE --> RES
        RES --> GM["gfx_observations + gfx_resource_candidates + gfx_resource_mapping + gfx_mapping_conflicts"]
    end
    subgraph bot["ResourceDatabase (runs locally with uv)"]
        direction LR
        CO["cell_overrides — runtime OCR confirmations"] --> RESOLVE
        GO["gfx_overrides — hand labels"] --> RESOLVE
        GM --> RESOLVE
        RESOLVE --> SUM["get_resource_summary(x, y): resource + cells"]
    end
```

| Question | Where it comes from |
| --- | --- |
| Which maps exist, at which world coordinate | `map_information` (view `maps`) |
| Which cells carry a harvestable node | `interactions` (`cell_id`) |
| **Which resource** is on that cell | `cell_overrides` (runtime) → `gfx_overrides` (hand) → `gfx_resource_mapping` (resolved global mapping, status + confidence) |
| Its name in French/English | `resources` view over `item` + `i18n` |

There is **no direct join in the client** between an interactive element and the resource it
represents (section 4): the server sends the resource type at runtime. One graphic can also cover
**several** resources (a tree graphic spans Frêne/Châtaignier/Noyer), so the association stays
ambiguous until evidence says otherwise — every map comparison contributes to one **global**
resolution (section 4), confirmed cell-by-cell by the bot in game, and cross-checked against
dofus-maps.com.

---

## 2. Extract our own database

`tools/map-extractor` (C#, .NET 8, AssetsTools.NET 3.0.5 + Microsoft.Data.Sqlite) writes one
SQLite file, `data/map_resources.sqlite` (gitignored, ~430 MB):

```bash
export DOTNET_ROOT="$HOME/.dotnet" && export PATH="$HOME/.dotnet:$PATH"
cd tools/map-extractor
dotnet run -c Release -- \
  "/Volumes/DOCUMENTS/Users/thomas/Library/Application Support/Ankama/Games/dofus/DofusContent/Content" \
  ../../data/map_resources.sqlite
```

What lands in the file:

| Group | Contents |
| --- | --- |
| One table per data class | every entry of every `Content/Data/data_assets_*dataroot.asset.bundle` root: `map_information`, `sub_area`, `super_area`, `world_map`, `item`, `weapon`, `spell`, `monster`, `quest`, `collectable`, `interactive`, `point_of_interest`, … (~200 classes + ~200 child tables) |
| `i18n` | every `Content/I18n/<lang>.bin` as `(language, id, text)` — 1.7 M strings |
| `interactions` | the interactive elements of every map bundle: `(map_id, world_id, cell_id, interactive_id, gfx_id)` — 31,416 rows |
| `farm_cells` | the cells flagged `farmCell` (368 game-wide, **zero** overlap with interactive cells: not the harvest signal) |
| Views | `maps`, `resources`, `resource_subarea_counts` — what the bot queries |

Naming and shape rules:

- Table name = the class name minus its `Data` suffix, snake_cased (`SubAreaData` → `sub_area`);
  column names are snake_cased field names (`subAreaId` → `sub_area_id`).
- Every table carries an explicit `rowid INTEGER PRIMARY KEY`; a class that has its own `id`
  field gets an index on it (the views and the bot join on it).
- A **list field** goes to its own child table `<table>_<field>` keyed by the parent's `rowid`:
  int-valued lists in a `value` column (`sub_area_harvestables`, `sub_area_map_ids`), anything
  richer (nested lists, `[subAreaId, count]` pairs) as JSON in a `json` column
  (`item_resources_by_subarea`), which the views read back with `json_extract`.
- `ManagedReference` fields (they point at another entry) are skipped: no value to store.

Field-name caveat: Dofus 3.7 renamed the interactive classes and their id field, so the
extractor maps both the old (`ClientInteractiveAnimatedElementTransform` → `m_interactionId`)
and the new (`ClientInteractiveMapAnimatedElement` → `<interactiveId>k__BackingField`) names.
**Re-verify these assumptions after a client update.**

---

## 3. The views the bot reads

```mermaid
erDiagram
    map_information ||--o{ interactions : "id = map_id"
    item ||--o{ item_resources_by_subarea : "rowid"
    sub_area ||--o{ sub_area_harvestables : "rowid"
    item ||--o{ i18n : "name_id = id"
    interactions ||--o{ gfx_overrides : "gfx_id"
    interactions |o--o{ cell_overrides : "map_id + cell_id (runtime truth)"
    interactions |o--o{ gfx_observations : "gfx_id (evidence, all sources)"

    maps {
        INTEGER map_id "view over map_information"
        INTEGER world_map
        INTEGER pos_x
        INTEGER pos_y
        INTEGER sub_area_id
    }
    resources {
        INTEGER item_id "harvestables of sub_area"
        TEXT name_en "item.name_id + i18n"
        TEXT name_fr
    }
    resource_subarea_counts {
        INTEGER item_id
        INTEGER sub_area_id
        INTEGER count "expected nodes per sub-area"
    }
    gfx_observations {
        TEXT source "runtime / hand / dofus_maps / client_subarea"
        TEXT coord "world:x:y, or '*' for aggregate evidence"
        INTEGER map_id
        INTEGER cell_id
        INTEGER gfx_id
        INTEGER item_id
        TEXT method "runtime_ocr / hand_label / hungarian_counts / distribution"
        INTEGER exact "1 = exact cell-level, 0 = inferred or aggregate"
        INTEGER sub_area_id
    }
    gfx_resource_candidates {
        INTEGER gfx_id
        INTEGER item_id
        INTEGER obs_count
        INTEGER maps "distinct coordinates supporting"
        INTEGER subzones "distinct sub-areas (runtime)"
        INTEGER verified_count "exact runtime/hand observations"
        REAL share "observation share within the gfx"
    }
    gfx_resource_mapping {
        INTEGER gfx_id
        INTEGER item_id
        TEXT status "CONFIRMED/PROBABLE/AMBIGUOUS/EXCEPTION/CANDIDATE/UNKNOWN"
        REAL confidence
        TEXT updated_at
    }
    gfx_mapping_conflicts {
        INTEGER map_id
        INTEGER gfx_id
        INTEGER item_id
        TEXT reason "runtime_disagreement / dofus_runtime_mismatch / runtime_disagrees / disagrees_mapping / count_mismatch"
    }
    cell_overrides {
        INTEGER map_id
        INTEGER cell_id
        INTEGER gfx_id
        INTEGER item_id "confirmed in game"
        TEXT source
    }
```

`resources` = the items listed by `sub_area_harvestables`, named through `i18n`; 254 rows.
`resource_subarea_counts` = `item_resources_by_subarea` flattened (4,078 rows), the *expected*
per-sub-area distribution used by the correlation evidence. `SubAreaData.harvestables` records presence
only, and its sub-area set is identical to `resourcesBySubarea`'s (verified: 0 mismatches), so
one table carries both.

---

## 4. Why the resource type is not free

Verified against the local client and the reference release:

| Fact | Value | Consequence |
| --- | --- | --- |
| Map-bundle `interactiveId` | 435,674 – 542,197 (19,253 distinct) | a per-instance id |
| `interactive.id` | 1 – 502 (471 entries, `id` + `name_id` only) | **does not join** to `interactiveId` |
| `gfx_id` distinct on maps | 223 (206 – 10,041) | a graphic can span **several** resources (group mode, below) |
| `collectable` root | 150 entries, `gfx_id` always 0 | no join there either |
| Interactive element fields | `position, rotation, scale, color, gfx_id, display_behaviour, cell_id, play_animation, player_guild_customisable, requires_server_update, min/max_delay, is_staging_target, background, display_order, interactive_id` | **no type/collectable field** |

So `gfx_id → item_id` must be produced by us. The resolver (`services/gfx_resolution.py`)
collects evidence from three sources, in strength order, and aggregates it **globally** — a gfx
is one graphical asset reused across maps, so every map comparison reinforces, challenges or
refines the same global knowledge base:

- **Runtime / hand confirmations (authoritative, exact).** `cell_overrides(map_id, cell_id, gfx_id,
  item_id, source)` — what the bot saw in game (OCR of the harvest tooltip), written by
  `ResourceDatabase.record_cell_resource`. `gfx_overrides(gfx_id, item_id)` — hand labels from
  the worklist CSV (`apply_gfx_overrides`). A confirmation for a specific cell outranks every
  gfx-level association.
- **Dofus Maps per-map inference (map-level, inferred).** For every coordinate present in both
  datasets, the deduplicated graphic counts are matched against the dofus-maps resource counts
  with the Hungarian algorithm; only pairs whose counts match exactly become observations.
  Dungeon rooms share the entrance coordinate, so observations merge across the `map_id`s of a
  coordinate. No cell identity is claimed — this is aggregate evidence, kept separate from exact
  matches.
- **Client sub-area correlation (aggregate).** Each graphic's per-sub-area node counts are
  correlated against each resource's expected counts (Jaccard + Pearson + Spearman + cosine);
  the best-ranked resource per graphic becomes one observation.

Aggregation (`gfx_resource_candidates`) counts observations, **distinct maps**, distinct
sub-areas and exact verifications per (gfx, item) candidate — distinct maps/subareas weigh above
raw counts, because repeated observations from the same map are correlated. The resolver then
assigns a status per gfx:

| Status | Meaning |
| --- | --- |
| CONFIRMED | exact runtime/hand evidence, not contradicted elsewhere |
| PROBABLE | ≥ 3 distinct supporting maps with a clear margin over the runner-up |
| EXCEPTION | two resources each strongly supported on the same graphic (shared graphic) |
| AMBIGUOUS | close call between candidates, or exact evidence contradicted by strong map evidence |
| CANDIDATE | thin support only (e.g. correlation alone) |
| UNKNOWN | no evidence at all |

Confidence is the evidence share of the winning candidate (1.0 for CONFIRMED); it represents
evidence quality, not observation quantity. Every contradiction is recorded in
`gfx_mapping_conflicts` (runtime disagreement, Dofus-Maps contradiction, count mismatches)
rather than silently resolved. Raw data is never deleted; observations are a deterministic
snapshot, so reprocessing the same dataset is idempotent and a previously confirmed mapping is
reconsidered when new evidence appears. Fishing spots are a known exception: three spot graphics
shared by several fish of the same level band.

The steps after extraction are all idempotent. The primary pipeline is what the Docker job runs
(section 6); locally with `uv`:

```bash
uv run python scripts/fetch_dofus_maps.py        # dofus-maps cache (harvest + resources)
uv run python scripts/build_gfx_mapping.py       # observations + candidates + mapping + conflicts + report CSVs
```

The hand-label flow still works as a refinement of the ambiguous graphics:

```bash
uv run python - <<'PY'
from bot_dofus_3.services.map_resources import build_gfx_worklist, apply_gfx_overrides
build_gfx_worklist("data/map_resources.sqlite", "data/gfx_worklist.csv")
# edit data/gfx_worklist.csv, then:
apply_gfx_overrides("data/map_resources.sqlite", "data/gfx_worklist.csv")
PY
```

### The sprite sheet, for labelling by eye

`tools/sprite-export` (C#, AssetsTools.NET + AssetsTools.NET.Texture) decodes the client's
compressed textures (DXT/BC/ASTC) into PNGs, and writes a map graphic only when it comes from
the bundle of its own id range (`mapgfx_1x_600` holds 600..699), because those bundles also
carry unrelated sprites with the same numbers:

```bash
sqlite3 data/map_resources.sqlite "select distinct gfx_id from interactions" > /tmp/gfx_ids.txt
./tools/sprite-export/bin/Release/net8.0/sprite-export "<client>/DofusContent/Content" data/sprites /tmp/gfx_ids.txt
# item icons: the icon_id of every harvestable, written to data/sprites/items
uv run python tools/sprite-export/build_page.py data/map_resources.sqlite data/sprites data/sprites/index.html
```

`data/sprites/index.html` lists every gfx id with its sprite (or "no png"), its node and
sub-area counts, the resolved mapping's best candidate + that item's icon, and a field to type the resource
(id or name, type-ahead). "Download labels.csv" gives a `gfx_id,item_id` file that
:func:`apply_gfx_overrides` loads directly; "keep my labels" holds the entries in the browser
between reloads.

> Only **24 of the 223** map graphics are in the downloaded `Map/Textures/1x` set: 10 range
> bundles are absent from this install (`2400`…`2900`, `5200`, `5800`, `5900`, `6900`), so the
> launcher's **Repair** is what brings the rest. Until then, label the row by what the node
> looks like in game (the guess icon next to it is the candidate).

---

## 5. What the bot gets

`src/bot_dofus_3/services/map_resources.py`:

| Call | Answers |
| --- | --- |
| `get_map_resources(x, y, world_map=)` | every interactive cell of map `(x,y)` → `ResourceCell(map_id, cell_id, gfx_id)` |
| `get_resource(gfx_id)` | the resolved `ResourceInfo(item_id, name_en, name_fr, match_score, verified, status, confidence)` |
| `get_candidates(gfx_id)` | every aggregated candidate for a gfx, best evidence first |
| `mapping_of(gfx_id)` | `(item_id, status, confidence)` of the resolved mapping, or None |
| `resolved_resource(map_id, cell_id, gfx_id)` | the resource the bot may target: runtime-confirmed, else PROBABLE/CONFIRMED |
| `get_resource_summary(x, y, world_map=)` | the harvest answer per map: `ResourceSummary(item_id, name_fr, cells=(0, 4, …), verified)` — a cell's runtime confirmation wins over the gfx-level guess |
| `record_cell_resource(map_id, cell_id, gfx_id, item_id, source)` | store what the bot confirmed in game into `cell_overrides` (idempotent) |
| `count_at(x, y)` | how many interactive elements the map holds |

`(x, y)` is not unique (instance/dungeon maps share coordinates, many at `(0, 0)`), hence the
optional `world_map` and the `map_id` in the results.

The bot's harvest loop: arrive at a map → `get_resource_summary` (composition + resolved statuses)
→ a quick visual check narrows the group (tree vs ore) → target the node and OCR the harvest
tooltip → `record_cell_resource` writes the confirmed resource. The database self-fills as it
plays; every ambiguous cell resolves the first time it is harvested.

---

## 6. The Docker data-prep job

Everything that turns a local Dofus 3 install into the database runs in Docker
(`docker/Dockerfile` + `docker/entrypoint.sh`). The image carries the .NET client extractor and
the Python/uv mapping scripts; **all results are written to a mounted volume on your machine,
never into the image.** The bot itself still runs locally with `uv`.

```bash
# build + run: <dofus-folder> contains Content/ (or DofusContent/Content)
./docker/run-data-job.sh "/path/to/your/dofus-folder" ./data
```

The entrypoint runs three idempotent steps into `$DATA_DIR` (default `/data`):

| Step | Tool | Output |
| --- | --- | --- |
| 1. extract the client database | `map-extractor` (.NET, pre-built in the image) | `map_resources.sqlite` |
| 2. fetch the dofus-maps cache | `scripts/fetch_dofus_maps.py` | `dofus_maps_harvest.json`, `dofus_maps_resources.json` |
| 3. resolve the mapping | `scripts/build_gfx_mapping.py` | `gfx_observations` / `gfx_resource_candidates` / `gfx_resource_mapping` / `gfx_mapping_conflicts` tables, `gfx_resolution_report.csv` + `gfx_resolution_conflicts.csv` |

`DOFUS_CONTENT` (the client `Content` dir) and `DATA_DIR` are env vars; the entrypoint auto-detects
`/dofus/Content` or `/dofus/DofusContent/Content` when `DOFUS_CONTENT` is unset. Re-run
`scripts/fetch_dofus_maps.py` any time the site updates, then step 3 again.

---

## 7. Open questions / TODO

- **Labels are per client version.** The 223 gfxIds and the labels must be redone when Ankama
  renames graphics; `gfx_overrides` is the file to keep, and `data/` is gitignored, so keep a
  copy of the labelled CSV if the labels matter to you.
- **Map geometry is not extracted** (walkable cells, altitudes, portals from `cellsData`): the
  bot sees it live in-game. `cellsData` carries `cell_number, speed, map_change_data, move_zone,
  linked_zone, mov, los, farm_cell, visible, havenbag_cell, altitude, red, blue, arrow` per
  cell (~1.5 k cells per map) — dump it only when pathfinding needs it.
- Monster/creature positions, NPCs, portals and the world-map overlays are in the raw tables
  (`monster`, `monster_subareas`, `npc`, `map_scroll_action`, `world_map`, …) and ready to be
  turned into bot queries.
- `farm_cells` is kept only to show why it is not the harvest signal; it can be dropped once
  nothing reads it.
- **Per-cell species for shared graphics is runtime-only.** No offline source (client, dofus-maps)
  says which species sits on a shared-graphic cell; the server decides. `gfx_resolution` keeps the
  candidate evidence and the shared-graphic ambiguity explicit (EXCEPTION/AMBIGUOUS), and
  `cell_overrides` fills the exact answer as the bot harvests. dofus-maps is kept for
  routing/planning (per-map composition) and as evidence, not as per-cell ground truth.
