"""Dashboard router: the harvest resources and their confidence."""

from __future__ import annotations

from bot_dofus_3.application.studio import get_dashboard
from bot_dofus_3.presentation.http.dependencies import DofusMapsDep, StudioStoreDep
from bot_dofus_3.presentation.http.routes import create_api_router
from bot_dofus_3.presentation.http.schemas import DashboardRow

router = create_api_router(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
def dashboard(store: StudioStoreDep, maps: DofusMapsDep) -> list[DashboardRow]:
    return [DashboardRow.model_validate(row) for row in get_dashboard(store, maps)]
