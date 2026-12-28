"""Ports: the structural types the use cases depend on.

A port exists only at a real boundary (side effect, second implementation, or
test seam). Adapters in :mod:`bot_dofus_3.infrastructure` implement them
structurally; concrete adapters are instantiated in ``bootstrap.py`` only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from bot_dofus_3.domain.movement import Direction
from bot_dofus_3.domain.resources import ResourceCell, ResourceSummary

__all__ = [
    "CapturedFrame",
    "DofusMaps",
    "HarvestClient",
    "LoggerLike",
    "MoveClient",
    "ResourceStore",
    "SmokeClient",
    "StudioStore",
]


class CapturedFrame(Protocol):
    """A captured screen frame: the crop/size/save surface the harvest loop uses.

    Infrastructure hands the loop a PIL image, which satisfies this structurally;
    the application layer stays free of third-party imports (architecture rule 001).
    """

    @property
    def size(self) -> tuple[int, int]: ...

    def crop(self, box: tuple[int, int, int, int]) -> CapturedFrame: ...

    # Positional-only: PIL's saver names the parameter fp; / keeps Image assignable.
    def save(self, path: str | Path, /) -> None: ...


class StudioStore(Protocol):
    """The SQLite-backed studio surface: review reads + manual mapping decisions.

    Decision writes keep the manual-association/history/override bookkeeping and
    rebuild the resolution pipeline, returning the same ``{"old", "new", ...}``
    shapes the studio has always produced.
    """

    def regions(self) -> list[dict[str, Any]]: ...

    def english_names(self) -> dict[int, str]: ...

    def mapping_pairs(self) -> list[tuple[int, int, str, float]]: ...

    def resource_maps(self, item_id: int, region: int | None = None) -> list[dict[str, Any]]: ...

    def map_cells(self, map_id: int) -> dict[str, Any]: ...

    def map_at(self, world: int, x: int, y: int) -> dict[str, Any] | None: ...

    def world_maps(self, world: int) -> list[dict[str, Any]]:
        """Every map of one world (``map_id``, ``world_map``, ``pos_x``, ``pos_y``),
        ordered by map id — the node set the path router resolves positions on."""
        ...

    def scroll_actions(self) -> list[dict[str, Any]]:
        """Raw ``map_scroll_action`` rows (edge flags + target map ids) for the
        path router's adjacency graph."""
        ...

    def cell_gfx(self, map_id: int, cell_id: int) -> int | None: ...

    def validate_association(
        self, gfx_id: int, item_id: int, notes: str = "", confidence: float = 1.0
    ) -> dict[str, object]: ...

    def reject_association(self, gfx_id: int, item_id: int, notes: str = "") -> dict[str, object]: ...

    def mark_ambiguous(
        self, gfx_id: int, item_id: int | None, notes: str = ""
    ) -> dict[str, object]: ...

    def remove_association(self, gfx_id: int, item_id: int | None) -> dict[str, object]: ...

    def bulk_validate(self, pairs: list[tuple[int, int]], notes: str = "") -> dict[str, object]: ...


class DofusMaps(Protocol):
    """The cached dofus-maps.com JSON files (resources, worlds, tiles, harvest counts)."""

    def resource_entries(self, job: str | None = None) -> list[dict[str, Any]]: ...

    def jobs(self) -> list[str]: ...

    def world_views(self) -> list[dict[str, Any]]: ...

    def harvest(self, world: int) -> list[dict[str, Any]]: ...


class ResourceStore(Protocol):
    """The database surface the harvest loop needs.

    ``ResourceDatabase`` satisfies it; test doubles can implement just this subset.
    """

    def get_map_resources(
        self, x: int, y: int, *, world_map: int | None = None
    ) -> list[ResourceCell]: ...

    def get_resource_summary(
        self, x: int, y: int, *, world_map: int | None = None
    ) -> list[ResourceSummary]: ...

    def mapping_of(self, gfx_id: int | None) -> tuple[int, str, float] | None: ...

    def resolved_resource(self, map_id: int, cell_id: int, gfx_id: int | None) -> int | None: ...

    def cell_resource(self, map_id: int, cell_id: int) -> int | None: ...

    def record_cell_resource(
        self, map_id: int, cell_id: int, gfx_id: int | None, item_id: int, source: str = "runtime"
    ) -> None: ...

    def resolve_item_id(self, normalized_text: str) -> int | None: ...


class MoveClient(Protocol):
    """Structural type: a client able to move the actor in a direction."""

    def move(self, direction: Direction) -> None: ...


class HarvestClient(Protocol):
    """Structural type: the pointer actions the harvest loop needs."""

    def hover(self, x: int, y: int) -> tuple[int, int]: ...

    def click(self, x: int, y: int) -> tuple[int, int]: ...


class SmokeClient(Protocol):
    """Structural type: the client actions the smoke-test runner needs."""

    def move(self, direction: Direction) -> None: ...

    def click(self, x: int, y: int) -> tuple[int, int]: ...


class LoggerLike(Protocol):
    """Structural type: an object exposing a ``log(message) -> str`` method."""

    def log(self, message: str) -> str: ...
