# GFX_ID → texture association: investigation notes

**Date:** 2026-12-19 · **Status:** RESOLVED 2026-12-20 — see §8 (the two-gfx-space finding)
**Owner:** Thomas (domain/game) + agent (tooling)

---

## TL;DR

We built the **GFX Mapping Studio** (web tool, works). The open question is **how a
`gfx_id` actually resolves to the picture the game renders**. Our working hypothesis
(*"texture named `<gfx_id>` in `mapgfx_1x_<range>`"*) is **challenged by in-game
observation** and is **not proven**. Tomorrow we trace the real sprite-loading scheme
before trusting any gfx→image mapping.

---

## 1. What exists today (context)

- **Studio** (`src/bot_dofus_3/studio/`): FastAPI + static SPA. GFX queue, candidates,
  resource selector, validate/reject/ambiguous, history, conflicts, stats. Manual decisions
  live in `gfx_manual_associations` / `gfx_mapping_history` and are re-applied by
  `gfx_resolution.resolve()`. 177 tests pass; ruff + ty clean.
- **Asset inventory** (`tools/asset-inventory` → `data/assets/assets.sqlite` + `thumbs/`):
  233,076 assets — Texture2D 117,625 · Sprite 113,409 · GameObject 1,997 · Material 39 ·
  Mesh 6. Metadata only; binaries separate.
- **Client**: IL2CPP (`global-metadata.dat` 41 MB; `MacOS/Dofus` is a 151 KB stub — no
  decompilable managed code). `catalogs.json` + per-folder `catalog_*.bin` are **Unity
  Addressables** catalogs (`AddressablesMainContentCatalogA`).
- **Catalog coverage** (local): `Map/Textures/1x`, `Map/Textures/Effects`, `Map/Data`,
  `Data`, `Characters/Bones|Skins|Vfx`, `Picto`. **Absent locally:** `Textures/2x`,
  `Textures/4x`, `Animations/Props`.
- **Catalog is 1:1 with local bundles** (1,020 mapgfx entries = 1,020 local files, 0 hidden).

---

## 2. The hypothesis and the evidence

**Hypothesis (working):** `gfx_id` → the Texture2D **named `<gfx_id>`** inside
`mapgfx_1x_<gfx_id − gfx_id%100>`.

**Evidence FOR:**
- Probed `mapgfx_1x_600`: contains Texture2D named `600, 641, 645, 650, 651, 653, 654…`
  (small standalone sprites, 40×40…112×196) — naming aligns with gfx ranges.
- gfx 650 → Bois de Frêne (tree), gfx 682 → renders as a treasure (see §3).
- `tools/sprite-export` already uses this rule to produce `data/sprites/gfx/<id>.png`.

**Evidence AGAINST / unresolved:**
- **Only 43 of 223** harvest gfx have a local Map/Textures texture (24 mapgfx + 19
  Effects masks). The other 180 have no texture named after them anywhere local.
- Thomas: **the download is complete and the game runs fine** (no repair button) — so all
  graphics the game uses *are* local. This contradicts "180 missing" **if** the hypothesis
  is right and all 223 are rendered node graphics.
- Thomas (in-game): **gfx 682 is a treasure**, resource **Bois d'Oliviolet**; the texture
  named 682 "doesn't look like" the resource.

---

## 3. The gfx 682 case (the crux)

| Image | What it is |
| --- | --- |
| texture `682` (`mapgfx_1x_600`, 84×84) | golden **treasure-chest** object |
| icon `38481` (Bois d'Oliviolet) | green/gold **wood log** + purple flowers |
| DB | `gfx 682 → item 2357 (Bois d'Oliviolet)`, PROBABLE, conf 1.0 |

Two readings, both plausible — **must be disambiguated tomorrow:**

- **(A) Association holds; confusion is node-vs-resource.** texture 682 = treasure = what
  gfx 682 renders in-game (Thomas: "GFX 682 is a treasure"). The chest is the *node*; the
  log is the *yield*. Different images by design → hypothesis survives for 682.
- **(B) Association is wrong / mapping is wrong.** If the Bois d'Oliviolet *node* is a tree
  (not a chest), then texture 682 is not that node's graphic, and/or `682 → 2357` is a
  statistical error the studio must correct.

Thomas's "download complete" claim pushes toward **(B)** or toward "the 223 gfx ids are not
all rendered node graphics."

---

## 4. What the IL2CPP metadata revealed (rendering pipeline)

Names only (logic is compiled C++), but the architecture is clear:

- `ClientInteractiveMapAnimatedElement` / `ClientInteractiveMapElement` /
  `IClientInteractiveMapElement` — interactive elements, each with a **`gfxId`** field
  (+ `DefaultGfxId`).
- `Core.Rendering.Map` → `MapElementFactory`, `MapAtlasFactory.cs`,
  `MapAtlasGeometryVertex.cs`, **`SpriteLoader.cs`**.
- `ElementAtlas`, `AtlasDictionary`, `Texture2DAtlas`, **`:Sprites from Atlases Provider`**,
  `UnityEngine.AddressableAssets|AssetReferenceAtlasedSprite` → sprites are loaded **from
  atlases via Addressables**.
- Map bundle = MonoBehaviours only (no embedded textures); `backgroundMapElements` reference
  map elements via **`rid` (ManagedReference pathID)**; `particlesParameters` carry
  particle `gfxId`s.

⇒ The engine resolves gfxId→sprite through **SpriteLoader / atlas provider**, which may key
by a **name or index we haven't recovered** — not necessarily by texture filename.

---

## 5. Investigation plan (tomorrow)

1. **Recover the sprite-loader key scheme.** Extract the Addressables *sprite-provider*
   keys (not bundle names) from the catalog / metadata. Determine whether a gfxId maps to
   a sprite **name**, an **index**, or a **texture filename**. This settles (A) vs (B).
2. **Resolve the rid / ManagedReference question.** Do interactive elements reference their
   graphic by **pathID** (a real asset) rather than the numeric gfxId? If so, the numeric
   gfxId is a label and the true association is pathID→asset.
3. **Reconcile "download complete" vs "43/223".** Determine whether all 223 gfx ids are
   rendered node graphics or a subset (decorations / other interactives). Trace what the
   game loads per map (which gfxIds actually get a sprite).
4. **In-game verification of specific mappings.** Confirm what gfx 682's treasure actually
   yields (and a few others) so we can fix mapping errors directly via the studio.
5. **Act on the result.** If the association is confirmed → wire the studio to the correct
   source and re-extract. If not → build the correct resolver (sprite-provider keys /
   pathID) and re-run the inventory.

---

## 6. Decisions / questions for Thomas

- Which reading of gfx 682 is right — **(A)** node-is-treasure (association holds) or
  **(B)** the node should be a tree / the mapping is wrong?
- Can you confirm in-game what gfx 682 yields, and whether the Bois d'Oliviolet node is a
  tree or a chest?
- Do you agree the 223 gfx ids include non-harvest interactives (so "43 present" may be
  correct for harvest nodes)?

---

## 7. Tooling left in the repo (diagnostics from today)

- `tools/asset-inventory` — client bundle → metadata + thumbnails.
- `tools/sprite-export` — gfx/item texture → PNG (range-bundle rule).
- `tools/bundle-probe` — count asset classes in a bundle.
- `tools/field-dump` — dump MonoBehaviour base fields (found gfxId / rid structure).

*(Remove `bundle-probe` / `field-dump` if considered clutter.)*

---

## 8. Findings (2026-12-20) — RESOLVED: there are two gfx spaces

The client's map bundles (`Map/Data/mapdata_assets_world_*.bundle`) contain **two element
classes, each carrying its own `gfxId`**. The studio mixed them up.

### 8.1 The two classes (field-dump evidence)

| Class | Fields | gfxId resolves to |
| --- | --- | --- |
| `ClientMapElement` (decoration / visual) | position, rotation, scale, color, **gfxId**, displayBehaviour | per-map atlas `idsToRects[gfxId]` → Texture2D named `<gfxId>` in `mapgfx_1x_<range>` |
| `ClientInteractiveMapAnimatedElement` (interaction) | position, color, **gfxId**, cellId, `<interactiveId>` (uint32), outline-shader rid, flags | **no prefab rid**; gfxId is not an atlas key |

Verified on map 172229135 (bundle 657): **all 13 sampled decoration gfxIds are atlas keys**
(= texture names); **none of the interactive gfxIds (682, 681, 1018, 650, 648-701, 1289,
38481…) is an atlas key**. The original hypothesis "texture named `<gfx_id>`" is correct —
but only for the *decoration* class.

### 8.2 Interactive gfxIds are mostly invisible overlays

- Addressables catalog (`Map/Textures/1x/catalog_1.0.bin`): 66,033 sprite keys `1x-<id>`
  = the 66,037 mapgfx Texture2D names (231 sprites stored as `1x/<id>.png`, the rest as
  `<id>.png`).
- Of the **223 distinct harvest interactive gfxIds, only 24 have such a key/sprite**;
  199 have no sprite anywhere local → they are invisible interaction overlays
  (halo / click / harvest trigger), not rendered visuals.
- The few with sprites render *their* sprite: 682 → golden vault object
  (`1x/682.png`), 650 → yellow bush with red berries.

### 8.3 The node visual is the decoration on the same cell

**Frêne case** (world 1, -30,-62 → map 159647235, bundle 609; Dofus Maps: Bois de Frêne ×1):
interactives on cells 76/78/199/213/331/398 with gfx 3212/3213/650/653 — mostly sprite-less.
Decoration on interactive cell 78: gfx **51689 = a bundle of pale wood logs = the Bois de
Frêne visual**. The harvested-look graphic is a `ClientMapElement`, on the cell of an
invisible interactive.

**Oliviolet case** (world 1, -31,44 → map 172229135, bundle 657; Dofus Maps: ×2):
4 interactives, all gfx 682 (interactiveIds 510719-510757). Texture 682 is a golden vault,
not a tree. Decorations on the interactive cells: plants (73004/73006), a purple mass
(57186), rocks (58014), grass (53503). The flowering Oliviolet tree was **not** found among
local mapgfx textures (lavender+orange thumbnail scan: 0 hits) — it is on a cell the quick
extraction missed, or in a 2x/4x bundle not present locally.

⇒ **Reading (B) of §3 is correct**: `682 → 2357` is a Hungarian count-match coincidence
(4 vault interactives vs 2 trees), not a real association. The chest is not the Oliviolet
node; the association must be corrected in the studio.

### 8.4 Resource identity does not come from the interactive gfxId

- `interactive` data root (471 types, ids 1-502): names match resources
  ("Oliviolet" ↔ Bois d'Oliviolet, "Frêne" ↔ Bois de Frêne).
- The static `<interactiveId>` (huge uint32, e.g. 510757) is an element *instance* id,
  not a type id (interactive→gfx is 1:many; gfx→interactive is many:1).
- Server protobuf `InteractiveElement` carries `element_type_id` + skills — the runtime
  resource identity. The bot's OCR tooltip (`harvest.py`) remains the reliable per-cell source.

### 8.5 Consequences / next steps

1. `tools/map-extractor` must also extract `ClientMapElement` decorations (cell → gfxId);
   today `interactions` holds only the wrong (overlay) gfx space.
2. Studio visuals: a harvest cell's picture = the **decoration** gfxId on that cell →
   mapgfx texture named `<decoration gfxId>` (always an atlas key, always local).
3. Resource association should be per-cell (interactive type name / OCR / Dofus Maps),
   not global count-matching over interactive gfxIds.
4. Immediate: reject / mark AMBIGUOUS `682 ↔ 2357`; distrust PROBABLE mappings derived
   from Hungarian matching of interactive gfxIds.

### 8.6 Still open

- Runtime role of the sprite-less interactive gfxIds (655, 681, 3212, 3213…).
- The exact Oliviolet tree texture (not in local 1x/Effects).
- Whether the 24 sprite-bearing interactive gfxIds ever render as node visuals.
