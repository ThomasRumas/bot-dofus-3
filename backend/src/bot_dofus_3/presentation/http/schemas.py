"""Boundary schemas: one Pydantic model per HTTP payload.

Request and response models live here and nowhere else — they never double as
domain/application models. Routes map use-case results into them explicitly
(``model_validate``); field order and optionality mirror the JSON the studio
frontend consumes.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bot_dofus_3.application.path_run import PathRunStep
from bot_dofus_3.application.pathing import MAX_ROUTE_STEPS
from bot_dofus_3.domain.movement import Direction

__all__ = [
    "AssociateResult",
    "CellAssociateRequest",
    "CellView",
    "DashboardRow",
    "ErrorResponse",
    "GfxPair",
    "HarvestPosition",
    "HarvestRunInfo",
    "HarvestRunResult",
    "HarvestRunStartRequest",
    "MapAt",
    "MapCells",
    "MappingRow",
    "PathRequest",
    "PathRoute",
    "PathRunStartRequest",
    "PathStep",
    "Region",
    "ResourceMap",
    "ReviewResource",
    "ViewerResource",
    "WorldView",
]


class CellAssociateRequest(BaseModel):
    """Confirm the resource of one cell's interactive gfx."""

    item_id: int
    notes: str = ""


class ErrorResponse(BaseModel):
    """The declared HTTP error payload: every failure path answers ``{"detail": ...}``."""

    detail: str


class GfxPair(BaseModel):
    """One gfx association of a dashboard resource."""

    gfx_id: int
    status: str
    confidence: float


class DashboardRow(BaseModel):
    """One harvest resource with its gfx pairs, best confidence first."""

    item_id: int
    name_fr: str
    name_en: str
    level: int | None
    job: str | None
    icon: int | None
    total: int | None
    pairs: list[GfxPair]


class ReviewResource(BaseModel):
    """One harvest resource of the Dofus Maps list, enriched with the English name."""

    item_id: int
    name_fr: str
    name_en: str
    level: int | None
    job: str | None
    icon: int | None
    total: int | None


class WorldView(BaseModel):
    """A visible world with the geometry + tile-grid metadata of the tile projection."""

    id: int
    name: str
    originX: int
    originY: int
    #: Upstream dofus-maps geometry is float32-derived (e.g. 69.5, 49.70000076293945);
    #: the union keeps the input type so payloads serialize exactly as the cache holds them.
    cellW: int | float
    cellH: int | float
    width: int | None
    height: int | None
    maxZoom: int
    tileSize: int


class HarvestPosition(BaseModel):
    """One harvest position of a world."""

    x: int
    y: int
    itemId: int
    count: int


class MapAt(BaseModel):
    """The map sitting at a world coordinate (marker-click jump target)."""

    map_id: int
    world_map: int
    pos_x: int
    pos_y: int


class ViewerResource(BaseModel):
    """A harvest resource of the viewer's resource picker."""

    item_id: int
    name: str
    level: int | None
    job: str | None
    icon: int | None


class Region(BaseModel):
    """A world region a map can be filtered by."""

    area_id: int
    name: str


class ResourceMap(BaseModel):
    """One map that can hold a resource (client sub-area chain)."""

    map_id: int
    world_map: int
    pos_x: int
    pos_y: int
    sub_area: str | None
    region: str | None
    area_id: int | None


class CellView(BaseModel):
    """One isometric cell of the review grid: expected resource + verification state."""

    cell_id: int
    gfx_ids: list[int]
    item_id: int | None
    verified: bool
    farm: bool


class MapCells(BaseModel):
    """The review grid of one map."""

    cells: list[CellView]
    farm_cells: list[int]


class MappingRow(BaseModel):
    """The resolved mapping of one gfx before/after a manual decision."""

    item_id: int | None
    status: str
    confidence: float
    source: str


class AssociateResult(BaseModel):
    """What a cell confirmation changed: previous mapping, new mapping, superseded guesses."""

    old: MappingRow | None
    new: MappingRow | None
    superseded: list[int]


class HarvestRunStartRequest(BaseModel):
    """Start one harvest run on a map (single-map mode of ``POST /api/bot/runs``).

    ``item_ids`` optionally restricts the sweep to the selected resources
    (intersection with the map's resources); omitted or null sweeps every
    resource the database lists. An empty selection is a client mistake:
    ``min_length`` rejects it with a 422.

    ``extra="forbid"`` keeps this mode exclusive with :class:`PathRunStartRequest`:
    the two are union members of the endpoint body, and a request carrying both
    modes' fields (or any unknown field) is a 422 rather than a silent pick.
    """

    model_config = ConfigDict(extra="forbid")

    map_x: int
    map_y: int
    item_ids: Annotated[list[int] | None, Field(min_length=1)] = None


class HarvestRunResult(BaseModel):
    """What a finished harvest run gathered."""

    available: int
    harvested: int
    rounds: int


class HarvestRunInfo(BaseModel):
    """The bot-control run snapshot the frontend polls."""

    state: Literal["idle", "running", "stopping", "stopped", "completed", "error"]
    map_x: int | None
    map_y: int | None
    result: HarvestRunResult | None
    error: str | None
    #: Path-run progress (feature 016): null in single-map mode. ``map_index``
    #: is 1-based; ``map_x``/``map_y`` are the CURRENT map during a path run.
    map_id: int | None = None
    map_index: int | None = None
    map_count: int | None = None


class PathRequest(BaseModel):
    """Generate the harvest route for one zone + resource selection.

    ``item_ids`` must not be empty: generating a route for nothing selected is
    a client mistake, rejected with a 422 (``min_length``).
    """

    world: int
    item_ids: Annotated[list[int], Field(min_length=1)]


class PathStep(BaseModel):
    """One map visit of the route.

    ``direction`` is the move that reaches the NEXT entry (null on the last);
    ``item_ids`` lists the selected resources the map holds ([] for transit).
    ``is_waypoint`` marks the optimizer's planned stops (feature 022): a walk
    pass-through of a dropped selected map keeps ``item_ids`` (bonus harvest)
    but is not a waypoint. It defaults to True, so hand-crafted paths keep
    counting every harvest entry (the feature 021 behavior).
    The literals mirror :class:`~bot_dofus_3.domain.movement.Direction` values.
    """

    map_id: int
    world_map: int
    pos_x: int
    pos_y: int
    item_ids: list[int]
    is_waypoint: bool = True
    direction: Literal["north", "south", "east", "west"] | None


class PathRunStartRequest(BaseModel):
    """Start one harvest run along an ordered path (path mode of ``POST /api/bot/runs``).

    ``path`` mirrors feature 015's route steps exactly — the same :class:`PathStep`
    model — and the launch asserts the character is already on the first step
    (Q6a). The path is ephemeral: generated for preview, sent with the launch,
    not persisted. ``item_ids`` gates every map's harvest (cells whose discovered
    resource is selected); omitted or null harvests every discovered resource. An
    empty path, or more than ``MAX_ROUTE_STEPS`` planned waypoints (feature 022:
    the cap counts ``is_waypoint`` harvest entries — walk pass-throughs of
    dropped selected maps are bonus harvest, not planned stops), is a client
    mistake: the bounds reject both with a 422. ``extra="forbid"`` keeps this
    mode exclusive with :class:`HarvestRunStartRequest`.
    """

    model_config = ConfigDict(extra="forbid")

    path: Annotated[list[PathStep], Field(min_length=1)]
    item_ids: Annotated[list[int] | None, Field(min_length=1)] = None

    @model_validator(mode="after")
    def _harvest_steps_within_cap(self) -> PathRunStartRequest:
        steps = {step.map_id for step in self.path if step.is_waypoint and step.item_ids}
        if len(steps) > MAX_ROUTE_STEPS:
            raise ValueError(f"path holds {len(steps)} harvest steps, max {MAX_ROUTE_STEPS}")
        return self

    def to_domain(self) -> list[PathRunStep]:
        """The path as application steps — the explicit boundary mapping.

        ``world_map`` narrows each map's harvest database lookups to the step's
        world (the 019 discovery pass: shared coordinates exist in several
        worlds). The per-step ``item_ids`` tell the runner whether Dofus Maps
        knows a selected resource on the map; an empty list marks a transition.
        The launch's global selection still controls which resources are harvested.
        """
        return [
            PathRunStep(
                map_id=step.map_id,
                world_map=step.world_map,
                pos_x=step.pos_x,
                pos_y=step.pos_y,
                direction=Direction(step.direction) if step.direction is not None else None,
                item_ids=step.item_ids,
            )
            for step in self.path
        ]


class PathRoute(BaseModel):
    """The ordered route: ≤``MAX_ROUTE_STEPS`` harvest steps, adjacent entries.

    ``step_count`` counts the planned harvest steps (waypoints) and
    ``resource_count`` their harvest nodes — a walk pass-through of another
    selected map stays visible in ``maps`` (``is_waypoint=False``, bonus
    harvest) but is not counted, and a revisited map counts once; ``map_count``
    counts every route entry, transit included.
    """

    maps: list[PathStep]
    step_count: int
    map_count: int
    resource_count: int
