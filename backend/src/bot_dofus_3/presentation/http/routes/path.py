"""Path router: generate the ordered harvest route for a zone + resources."""

from __future__ import annotations

from bot_dofus_3.application.pathing import generate_route
from bot_dofus_3.presentation.http.dependencies import DofusMapsDep, StudioStoreDep
from bot_dofus_3.presentation.http.routes import create_api_router
from bot_dofus_3.presentation.http.schemas import PathRequest, PathRoute

router = create_api_router(prefix="/api", tags=["path"])


@router.post("/path")
def generate_path(body: PathRequest, store: StudioStoreDep, maps: DofusMapsDep) -> PathRoute:
    return PathRoute.model_validate(generate_route(store, maps, body.world, body.item_ids))
