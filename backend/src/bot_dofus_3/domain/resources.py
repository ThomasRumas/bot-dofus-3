"""Resource entities: the plain data the harvest loop and the resource database exchange."""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["ResourceCell", "ResourceSummary"]


@dataclass(frozen=True)
class ResourceCell:
    """One interactive element on a map: which map, which cell, which graphic."""

    map_id: int
    cell_id: int
    gfx_id: int | None


@dataclass(frozen=True)
class ResourceSummary:
    """One resource on a map: what it is and which cells hold it."""

    item_id: int
    name_en: str | None
    name_fr: str | None
    cells: tuple[int, ...]
    verified: bool = False
