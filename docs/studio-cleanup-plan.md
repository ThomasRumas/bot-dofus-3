# Studio cleanup & redesign plan

**Date:** 2026-12-20 · **Status:** plan (awaiting approval) · **Scope:** GFX Mapping Studio

Goal: strip the studio down to **resource ⇄ gfx associations with a tiered confidence score**,
drop every asset/sprite/gfx-browsing feature, and add a dashboard over the 86 harvest resources.

---

## 1. What is removed (huge cleanup)

```mermaid
flowchart LR
  subgraph remove["REMOVE"]
    A[assets.py<br/>asset browser + thumbnails]
    Q[queries.py:<br/>gfx_page gfx_detail<br/>conflicts history stats<br/>resource_page asset_name_ids]
    V[views in app.js:<br/>gfx assets conflicts<br/>history resources stats]
    E[/api/assets /api/thumb<br/>/api/gfx* /api/bulk-validate<br/>/api/conflicts /api/history /api/stats<br/>/sprites /thumbs mounts/]
  end
  subgraph keep["KEEP"]
    R[review.py<br/>resources regions maps cells]
    M[mapping.py<br/>human validation writes]
    C[confidence.py  NEW<br/>tier scoring]
    D[dashboard view  NEW]
    RV[review view  trimmed]
  end
  remove -.->|deleted| keep
```

Removed feature set: asset browsing, sprite/thumbnail preview, the gfx-centric workspace
(list/detail/associate/bulk), conflicts, history, old stats, old resource browser.
Kept: the 86-resource list, region+map filters, cell review/confirm, human validation,
and a new confidence dashboard.

---

## 2. Confidence scoring — the five tiers (descending)

Evidence is ranked by source; the score is dominated by the highest tier present.

```mermaid
flowchart TD
  T1["T1 · Bot confirmation by cells<br/>runtime cell_overrides (OCR)"] --> W
  T2["T2 · Bot global gfx association<br/>runtime-derived gfx mapping on other maps"] --> W
  T3["T3 · Human validation<br/>manual gfx + hand cell labels"] --> W
  T4["T4 · Dofus Maps validation<br/>exact per-coordinate counts"] --> W
  T5["T5 · Hungarian validation<br/>count-match inference"] --> W
  W["weighted sum<br/>T1>T2>T3>T4>T5"] --> SC["confidence 0..1 + status"]
  SC --> S1[CONFIRMED: T1 or T3 dominant]
  SC --> S2[PROBABLE: T2 or T4 dominant]
  SC --> S3[CANDIDATE / AMBIGUOUS: only T5 or conflicting]
```

Proposed weights (tunable): `T1=4, T2=3, T3=3, T4=2, T5=1`.
`confidence = Σ(weight × evidence_count) / Σ(all weights × counts)`, status from the top tier.
This replaces the current ad-hoc `VERIFY_WEIGHT/maps` scoring in `gfx_resolution.resolve`.

---

## 3. Data / resolution flow

```mermaid
flowchart LR
  DB[(map_resources.sqlite)] --> OBS[collect observations<br/>cells + gfx + dofus + hungarian]
  OBS --> AGG[aggregate per (gfx, resource)]
  AGG --> CONF[confidence.py tier scoring]
  CONF --> DASH[dashboard: 86 resources<br/>+ best gfx + score + status]
  CONF --> UI[review: resource -> maps -> confirm]
  UI -->|human confirm| MAN[gfx_manual_associations]
  MAN --> OBS
```

---

## 4. UI flow (what the user sees)

```mermaid
flowchart TD
  D[Dashboard: 86 resources<br/>confidence + status] --> Sel
  Sel[Select one resource] --> RF[Region filter:<br/>only regions that have maps]
  RF --> ML[Map list:<br/>only maps referencing the resource]
  ML --> Grid[Map grid: confirm gfx -> resource]
  ML -.->|resource absent| Hide[map not listed]
```

- **Dashboard:** one row per resource: name, associated `gfx_id`, confidence score, status, top tier.
- **Select resource:** region dropdown shows only regions with ≥1 qualifying map; map dropdown
  shows only maps where the resource is referenced (client harvestable ∩ present). A map with no
  reference to the resource is never listed.
- **Grid/confirm:** clicking a cell validates `gfx_id → resource` globally (existing review endpoint).

---

## 5. New/changed modules

| Module | Change |
| --- | --- |
| `studio/confidence.py` | NEW: tier aggregation + score/status over the 5 sources. |
| `studio/review.py` | KEEP; add `resource_dashboard()` (86 rows + score) and region/map filtering that drops empty maps. |
| `studio/mapping.py` | KEEP (human validation writes). |
| `studio/app.py` | REMOVE asset/gfx/conflicts/history/stats endpoints; KEEP `/api/review/*` + new `/api/dashboard`. |
| `studio/assets.py`, `queries.py` | DELETE (or trim to nothing). |
| `static/app.js`, `index.html`, `style.css` | KEEP only `review` + `dashboard` views; delete the rest. |

---

## 6. Open questions for approval

1. Tier weights above (T1=4…T5=1) — accept, or different?
2. Should T2 (bot global) and T3 (human) swap? You listed human below bot; confirm that order.
3. Dashboard granularity: per-resource (best gfx + score) or per (resource, gfx) pair?
4. Keep `gfx_resolution.resolve` as the scorer, or replace it with `confidence.py`?