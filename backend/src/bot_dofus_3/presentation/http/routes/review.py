"""Review router: the human gfx -> resource confirmation workflow."""

from __future__ import annotations

from bot_dofus_3.application.studio import (
    associate_cell,
    get_map_cells,
    get_regions,
    get_resource_maps,
    get_review_resources,
)
from bot_dofus_3.presentation.http.dependencies import DofusMapsDep, StudioStoreDep
from bot_dofus_3.presentation.http.routes import create_api_router
from bot_dofus_3.presentation.http.schemas import (
    AssociateResult,
    CellAssociateRequest,
    ErrorResponse,
    MapCells,
    Region,
    ResourceMap,
    ReviewResource,
)

router = create_api_router(prefix="/api/review", tags=["review"])


@router.get("/resources")
def review_resources(store: StudioStoreDep, maps: DofusMapsDep) -> list[ReviewResource]:
    return [ReviewResource.model_validate(r) for r in get_review_resources(store, maps)]


@router.get("/regions")
def review_regions(store: StudioStoreDep) -> list[Region]:
    return [Region.model_validate(r) for r in get_regions(store)]


@router.get("/resources/{item_id}/maps")
def review_resource_maps(
    item_id: int, store: StudioStoreDep, region: int | None = None
) -> list[ResourceMap]:
    return [ResourceMap.model_validate(m) for m in get_resource_maps(store, item_id, region)]


@router.get("/maps/{map_id}/cells")
def review_map_cells(map_id: int, store: StudioStoreDep) -> MapCells:
    return MapCells.model_validate(get_map_cells(store, map_id))


@router.post(
    "/maps/{map_id}/cells/{cell_id}/associate",
    responses={400: {"model": ErrorResponse}},
)
def review_associate_cell(
    map_id: int, cell_id: int, body: CellAssociateRequest, store: StudioStoreDep
) -> AssociateResult:
    result = associate_cell(store, map_id, cell_id, body.item_id, body.notes)
    return AssociateResult.model_validate(result)
