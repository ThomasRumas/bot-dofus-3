# Documentation

Index of `bot-dofus-3` technical documentation. One line per document, grouped by kind.

| Document | Answers |
| --- | --- |
| [data/harvest-resources](data/harvest-resources.md) | How our **own** Dofus database is extracted from a local Dofus 3 Unity client (one table per game data class, i18n, map interactions — no dofus-sqlite dependency), and how a harvest cell gets its resource type (runtime/hand confirmations, Dofus Maps + Hungarian evidence aggregated into one global resolution with status + confidence). Schema, naming rules, views, and the bot queries. |
| [harvest-loop](harvest-loop.md) | The harvest loop: stick to one resource, grid-sweep every cell the DB lists for it via the grid mapper, per-session collected/skipped memory, discovery/association on each hover, fight pause. Full mermaid flow. |
| [studio](studio.md) | The GFX Mapping Administration Studio: dashboard of the harvest resources with tiered confidence (T1-T5), resource → region → map → cell review with global gfx validation, and the dofus-maps tile viewer. Data model, confidence tiers, limits. |