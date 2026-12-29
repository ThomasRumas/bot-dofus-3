# Documentation

Index of `bot-dofus-3` technical documentation. One line per document, grouped by kind.

## Architecture

| Document | Answers |
| --- | --- |
| [architecture/context](architecture/context.md) | C4 context: who uses the bot (operator) and which external systems it touches — Dofus client, Tesseract OCR, the client install and dofus-maps.com — and through what channel (desktop IO, subprocess, offline data job). |
| [architecture/containers](architecture/containers.md) | C4 containers: the studio API process (+ harvest run worker thread), the Vue SPA, the SQLite database, the dofus-maps JSON cache, the offline Docker data job — and how they communicate. |
| [architecture/components-backend](architecture/components-backend.md) | C4 components of the studio container: presentation → application → domain layering, ports & adapters, the `bootstrap.py` composition root; per-module responsibility tables. |

## Flows

| Document | Answers |
| --- | --- |
| [harvest-loop](harvest-loop.md) | The harvest loop itself: one discovery-and-harvest pass over the map's interactive cells, per-session memory, per-cell DB self-correction, the per-resource sweep alternative. Full mermaid flow. |
| [flows/harvest-run](flows/harvest-run.md) | Sequence of a single-map run: start (409 guard), worker desktop wiring, the cell loop, 2 s status polling, cooperative stop, error states. |
| [flows/path-run](flows/path-run.md) | Route generation (`POST /api/path`: BFS + nearest neighbour + 2-opt, the three 422s) and the autonomous path run: per-map harvest, cardinal hotkey moves, progress reporting. |
| [flows/review-confirmation](flows/review-confirmation.md) | Sequence of a human gfx → resource confirmation: manual evidence + history, pipeline rebuild, tier re-score, and the effect on bot targeting. |

## Studio & data

| Document | Answers |
| --- | --- |
| [studio](studio.md) | The GFX Mapping Administration Studio: dashboard of the harvest resources with tiered confidence (T1-T5), resource → region → map → cell review with global gfx validation, and the dofus-maps tile viewer. Data model, confidence tiers, limits. |
| [data/harvest-resources](data/harvest-resources.md) | How our **own** Dofus database is extracted from a local Dofus 3 Unity client (one table per game data class, i18n, map interactions — no dofus-sqlite dependency), and how a harvest cell gets its resource type (runtime/hand confirmations, Dofus Maps + Hungarian evidence aggregated into one global resolution with status + confidence). Schema, naming rules, views, and the bot queries. |

## Reference

| Document | Answers |
| --- | --- |
| [dependencies](dependencies.md) | Full dependency inventory: system tools (Python, uv, Node, Tesseract, macOS accessibility, Docker), backend and frontend libraries with what each is used for, external data sources, internal seams. |
| [grid-pixel-mapping](grid-pixel-mapping.md) | How a Dofus map cell (`cell_id` 0..559) becomes a window pixel and back: the staggered isometric grid, the viewport fit to the native 1270×876, both formulas with a worked example, the window → screen chain, the frontend mirror, and the limits. |
