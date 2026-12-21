"""Studio use cases: the dashboard, map viewer and human review workflow.

Each function is one use case: validate/raise -> orchestrate the ports -> return the
row shapes the presentation layer maps to its boundary models. Domain failures
(``MapNotFound``, ``CellGfxNotFound``) are raised here, never as HTTP errors.
"""

from __future__ import annotations

from typing import Any

from bot_dofus_3.application.ports import DofusMaps, StudioStore
from bot_dofus_3.domain.errors import CellGfxNotFound, MapNotFound

__all__ = [
    "associate_cell",
    "get_dashboard",
    "get_harvest_positions",
    "get_jobs",
    "get_map_at",
    "get_map_cells",
    "get_regions",
    "get_resource_maps",
    "get_review_resources",
    "get_viewer_resources",
    "get_worlds",
    "reject_association",
]


def get_dashboard(store: StudioStore, maps: DofusMaps) -> list[dict[str, Any]]:
    """One row per harvest resource with its associated gfx pairs + confidence score."""
    resources = get_review_resources(store, maps)
    by_item: dict[int, list[dict[str, Any]]] = {}
    for gfx_id, item_id, status, confidence in store.mapping_pairs():
        by_item.setdefault(item_id, []).append(
            {"gfx_id": gfx_id, "status": status, "confidence": confidence}
        )
    return [
        {**res, "pairs": sorted(by_item.get(res["item_id"], []), key=lambda p: -p["confidence"])}
        for res in resources
    ]


def get_review_resources(store: StudioStore, maps: DofusMaps) -> list[dict[str, Any]]:
    """The harvest resources Dofus Maps lists, enriched with the English name."""
    en = store.english_names()
    return [
        {
            "item_id": r["id"],
            "name_fr": r["name"],
            "name_en": en.get(r["id"], ""),
            "level": r.get("level"),
            "job": r.get("job"),
            "icon": r.get("icon"),
            "total": r.get("total"),
        }
        for r in maps.resource_entries()
    ]


def get_worlds(maps: DofusMaps) -> list[dict[str, Any]]:
    """Visible worlds with the geometry + tile-grid metadata the tile-map projection needs."""
    return maps.world_views()


def get_harvest_positions(maps: DofusMaps, world: int) -> list[dict[str, Any]]:
    """All harvest positions in one world: [{x, y, itemId, count}]."""
    return maps.harvest(world)


def get_map_at(store: StudioStore, world: int, x: int, y: int) -> dict[str, Any]:
    """The map whose position matches a harvest coordinate (so a marker click can
    jump the Reviewer to the exact map the resource sits on)."""
    m = store.map_at(world, x, y)
    if m is None:
        raise MapNotFound(f"no map at ({world}, {x}, {y})")
    return m


def get_jobs(maps: DofusMaps) -> list[str]:
    """Distinct harvesting jobs (Bûcheron, Mineur, …) from the resource list."""
    return maps.jobs()


def get_viewer_resources(maps: DofusMaps, job: str | None) -> list[dict[str, Any]]:
    """Harvest resources, optionally filtered by job, with level + icon."""
    return [
        {"item_id": r["id"], "name": r["name"], "level": r.get("level"),
         "job": r.get("job"), "icon": r.get("icon")}
        for r in maps.resource_entries(job)
    ]


def get_regions(store: StudioStore) -> list[dict[str, Any]]:
    """The world regions (Amakna, Astrub, Incarnam, …) a map can be filtered by."""
    return store.regions()


def get_resource_maps(
    store: StudioStore, item_id: int, region: int | None = None
) -> list[dict[str, Any]]:
    """Maps that can hold ``item_id`` (client sub-area chain), optionally region-filtered."""
    return store.resource_maps(item_id, region)


def get_map_cells(store: StudioStore, map_id: int) -> dict[str, Any]:
    """Per-cell expected resource for one map: verified override, else resolved gfx mapping."""
    return store.map_cells(map_id)


def associate_cell(
    store: StudioStore, map_id: int, cell_id: int, item_id: int, notes: str = ""
) -> dict[str, object]:
    """Confirm the resource of one cell's interactive gfx (a global gfx -> resource decision)."""
    # Confirming a cell validates its gfx globally (gfx -> resource), not per cell.
    gfx = store.cell_gfx(map_id, cell_id)
    if gfx is None:
        raise CellGfxNotFound(f"no interactive gfx on cell {cell_id} of map {map_id}")
    return store.validate_association(gfx, item_id, notes, 1.0)


def reject_association(
    store: StudioStore, gfx_id: int, item_id: int, notes: str = ""
) -> dict[str, object]:
    """Reject one candidate: it is excluded from the ranking on every rebuild."""
    return store.reject_association(gfx_id, item_id, notes)
