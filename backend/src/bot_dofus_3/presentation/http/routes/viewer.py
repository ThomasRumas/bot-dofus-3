"""Map viewer router: dofus-maps worlds, harvest overlays and resource picker."""

from __future__ import annotations

from bot_dofus_3.application.studio import (
    get_harvest_positions,
    get_jobs,
    get_map_at,
    get_viewer_resources,
    get_worlds,
)
from bot_dofus_3.presentation.http.dependencies import DofusMapsDep, StudioStoreDep
from bot_dofus_3.presentation.http.routes import create_api_router
from bot_dofus_3.presentation.http.schemas import (
    ErrorResponse,
    HarvestPosition,
    MapAt,
    ViewerResource,
    WorldView,
)

router = create_api_router(prefix="/api/viewer", tags=["viewer"])


@router.get("/worlds")
def viewer_worlds(maps: DofusMapsDep) -> list[WorldView]:
    return [WorldView.model_validate(w) for w in get_worlds(maps)]


@router.get("/harvest/{world}")
def viewer_harvest(world: int, maps: DofusMapsDep) -> list[HarvestPosition]:
    return [HarvestPosition.model_validate(p) for p in get_harvest_positions(maps, world)]


@router.get("/map-at", responses={404: {"model": ErrorResponse}})
def viewer_map_at(world: int, x: int, y: int, store: StudioStoreDep) -> MapAt:
    return MapAt.model_validate(get_map_at(store, world, x, y))


@router.get("/jobs")
def viewer_jobs(maps: DofusMapsDep) -> list[str]:
    return get_jobs(maps)


@router.get("/resources")
def viewer_resources(maps: DofusMapsDep, job: str | None = None) -> list[ViewerResource]:
    return [ViewerResource.model_validate(r) for r in get_viewer_resources(maps, job)]
