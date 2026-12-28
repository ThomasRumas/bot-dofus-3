"""FastAPI application factory: the studio's HTTP API + built frontend.

Accepts the wired ports (built in ``bootstrap.py``), stores them on ``app.state``
for the dependency aliases, mounts the routers, registers the domain-error
handlers (each translating once to its declared payload) and serves the built
Vue frontend (``frontend/dist``). No route logic lives here.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.types import Scope

from bot_dofus_3.application.ports import DofusMaps, StudioStore
from bot_dofus_3.application.runs import HarvestRunControl
from bot_dofus_3.domain.errors import (
    CellGfxNotFound,
    MapNotFound,
    NoActiveRun,
    NoHarvestPositions,
    RunAlreadyActive,
)
from bot_dofus_3.presentation.http.routes import bot, dashboard, path, review, viewer
from bot_dofus_3.presentation.http.schemas import ErrorResponse

logger = logging.getLogger(__name__)


class SpaStaticFiles(StaticFiles):
    """Static files with SPA fallback: unknown non-API paths serve ``index.html``.

    The Vue app uses web-history routing, so a direct request or reload on
    ``/viewer`` or ``/review`` must answer with the app shell. Paths under the
    ``/api`` prefix keep their JSON 404: the HTTPException propagates to
    FastAPI's default handler instead of being rewritten to HTML.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            # Starlette normalizes the path ("/api/" -> "api"), so the bare
            # prefix needs its own check or it would leak the SPA shell.
            if exc.status_code == 404 and path != "api" and not path.startswith("api/"):
                return await super().get_response("index.html", scope)
            raise


def create_app(
    studio_store: StudioStore,
    dofus_maps: DofusMaps,
    icons_dir: Path,
    runs: HarvestRunControl,
    studio_dist: Path,
) -> FastAPI:
    """Build the studio app from injected ports; ``icons_dir`` holds the map marker
    icons and ``studio_dist`` the built Vue frontend."""
    app = FastAPI(title="Dofus GFX Mapping Studio")
    app.state.studio_store = studio_store
    app.state.dofus_maps = dofus_maps
    app.state.runs = runs

    app.include_router(dashboard.router)
    app.include_router(viewer.router)
    app.include_router(review.router)
    app.include_router(bot.router)
    app.include_router(path.router)

    # Boundary validation translates once here: the framework's declared 422
    # payload (the HTTPValidationError shape), identical to FastAPI's default.
    @app.exception_handler(RequestValidationError)
    async def request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(exc.errors())})

    @app.exception_handler(MapNotFound)
    async def map_not_found(request: Request, exc: MapNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404, content=ErrorResponse(detail=str(exc)).model_dump()
        )

    @app.exception_handler(CellGfxNotFound)
    async def cell_gfx_not_found(request: Request, exc: CellGfxNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=400, content=ErrorResponse(detail=str(exc)).model_dump()
        )

    @app.exception_handler(RunAlreadyActive)
    async def run_already_active(request: Request, exc: RunAlreadyActive) -> JSONResponse:
        return JSONResponse(
            status_code=409, content=ErrorResponse(detail=str(exc)).model_dump()
        )

    @app.exception_handler(NoActiveRun)
    async def no_active_run(request: Request, exc: NoActiveRun) -> JSONResponse:
        return JSONResponse(
            status_code=409, content=ErrorResponse(detail=str(exc)).model_dump()
        )

    # Path generation: the payload is well-formed but unprocessable against the
    # world data (no state conflict, endpoints exist) — 422, translated once.
    @app.exception_handler(NoHarvestPositions)
    async def no_harvest_positions(request: Request, exc: NoHarvestPositions) -> JSONResponse:
        return JSONResponse(
            status_code=422, content=ErrorResponse(detail=str(exc)).model_dump()
        )

    # ---- static content ---------------------------------------------------------
    if icons_dir.exists():
        app.mount("/maps", StaticFiles(directory=icons_dir), name="maps")
    if studio_dist.is_dir():
        app.mount("/", SpaStaticFiles(directory=studio_dist, html=True), name="frontend")
    else:
        logger.warning(
            "http.frontend_dist_missing studio_dist=%s — serving the API only; "
            "run `npm run build` in frontend/ to serve the studio UI",
            studio_dist,
        )
    return app
