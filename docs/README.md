# Documentation

Index of `bot-dofus-3` technical documentation. One line per document, grouped by kind.

| Document | Answers |
| --- | --- |
| [data/harvest-resources](data/harvest-resources.md) | How our **own** Dofus database is extracted from a local Dofus 3 Unity client (one table per game data class, i18n, map interactions — no dofus-sqlite dependency), and how a harvest cell gets its resource type (hand-labelled `gfx_overrides`, distribution matcher as candidate only). Schema, naming rules, views, and the bot queries. |
| [harvest-loop](harvest-loop.md) | The harvest loop: stick to one resource, sweep every cell that can hold it via the grid mapper, per-session collected/skipped memory, discovery/association on each hover, clear-and-loop passes. Full mermaid flow. |