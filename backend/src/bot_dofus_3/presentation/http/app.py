"""FastAPI application factory: the studio's HTTP API + static frontend.

Accepts the wired ports (built in ``bootstrap.py``), stores them on ``app.state``
for the dependency aliases, mounts the routers, registers the domain-error
handlers (each translating once to its declared payload) and serves the static
frontend. No route logic lives here.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from bot_dofus_3.application.ports import DofusMaps, StudioStore
from bot_dofus_3.application.runs import HarvestRunControl
from bot_dofus_3.domain.errors import (
    CellGfxNotFound,
    MapNotFound,
    NoActiveRun,
    RunAlreadyActive,
)
from bot_dofus_3.presentation.http.routes import bot, dashboard, review, viewer

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def create_app(
    studio_store: StudioStore,
    dofus_maps: DofusMaps,
    icons_dir: Path,
    runs: HarvestRunControl,
) -> FastAPI:
    """Build the studio app from injected ports; ``icons_dir`` holds the map marker icons."""
    app = FastAPI(title="Dofus GFX Mapping Studio")
    app.state.studio_store = studio_store
    app.state.dofus_maps = dofus_maps
    app.state.runs = runs

    app.include_router(dashboard.router)
    app.include_router(viewer.router)
    app.include_router(review.router)
    app.include_router(bot.router)

    @app.exception_handler(MapNotFound)
    async def map_not_found(request: Request, exc: MapNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(CellGfxNotFound)
    async def cell_gfx_not_found(request: Request, exc: CellGfxNotFound) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(RunAlreadyActive)
    async def run_already_active(request: Request, exc: RunAlreadyActive) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(NoActiveRun)
    async def no_active_run(request: Request, exc: NoActiveRun) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    # ---- static content ---------------------------------------------------------
    if icons_dir.exists():
        app.mount("/maps", StaticFiles(directory=icons_dir), name="maps")
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")
    return app
