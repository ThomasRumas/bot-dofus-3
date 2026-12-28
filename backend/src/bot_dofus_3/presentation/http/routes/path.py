"""Path router: generate the ordered harvest route for a zone + resources."""

from __future__ import annotations

from bot_dofus_3.application.pathing import generate_route
from bot_dofus_3.presentation.http.dependencies import DofusMapsDep, StudioStoreDep
from bot_dofus_3.presentation.http.routes import create_api_router
from bot_dofus_3.presentation.http.schemas import ErrorResponse, PathRequest, PathRoute

router = create_api_router(prefix="/api", tags=["path"])


# 422 carries two shapes: NoHarvestPositions answers ErrorResponse ({"detail": str}),
# a malformed body answers the framework's validation payload. The route declares the
# domain model; the RequestValidationError handler owns the validation shape.
@router.post("/path", responses={422: {"model": ErrorResponse}})
def generate_path(body: PathRequest, store: StudioStoreDep, maps: DofusMapsDep) -> PathRoute:
    return PathRoute.model_validate(generate_route(store, maps, body.world, body.item_ids))
