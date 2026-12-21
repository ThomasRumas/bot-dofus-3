"""FastAPI application: the studio's trimmed HTTP API + static frontend.

Only the resource<->gfx review workflow and the confidence dashboard remain;
asset browsing, the gfx workspace, conflicts, history and stats were removed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bot_dofus_3.services.gfx_resolution import ensure_manual_schema, ensure_schema
from bot_dofus_3.studio import mapping, review
from bot_dofus_3.studio.config import StudioConfig

STATIC_DIR = Path(__file__).parent / "static"


class CellAssociateRequest(BaseModel):
    item_id: int
    notes: str = ""


def create_app(cfg: StudioConfig) -> FastAPI:
    app = FastAPI(title="Dofus GFX Mapping Studio")
    ensure_schema(cfg.db_path)
    ensure_manual_schema(cfg.db_path)

    # ---- dashboard: the 86 resources and their confidence ----------------------
    @app.get("/api/dashboard")
    def dashboard() -> list[dict[str, Any]]:
        return review.resource_dashboard(cfg.dofus_resources, cfg.db_path)

    # ---- dofus-maps tile viewer ------------------------------------------------
    @app.get("/api/viewer/worlds")
    def viewer_worlds() -> list[dict[str, Any]]:
        return review.viewer_worlds(cfg.dofus_worldmaps, cfg.dofus_tiles)

    @app.get("/api/viewer/harvest/{world}")
    def viewer_harvest(world: int) -> list[dict[str, Any]]:
        return review.viewer_harvest(cfg.dofus_maps, world)

    @app.get("/api/viewer/map-at")
    def viewer_map_at(world: int, x: int, y: int) -> dict[str, Any]:
        m = review.map_at(cfg.db_path, world, x, y)
        if m is None:
            raise HTTPException(404, f"no map at ({world}, {x}, {y})")
        return m

    @app.get("/api/viewer/jobs")
    def viewer_jobs() -> list[str]:
        return review.viewer_jobs(cfg.dofus_resources)

    @app.get("/api/viewer/resources")
    def viewer_resources(job: str | None = None) -> list[dict[str, Any]]:
        return review.viewer_resources(cfg.dofus_resources, job)

    # ---- human review workflow --------------------------------------------------
    @app.get("/api/review/resources")
    def review_resources() -> list[dict[str, Any]]:
        return review.harvest_resources(cfg.dofus_resources, cfg.db_path)

    @app.get("/api/review/regions")
    def review_regions() -> list[dict[str, Any]]:
        return review.regions(cfg.db_path)

    @app.get("/api/review/resources/{item_id}/maps")
    def review_resource_maps(item_id: int, region: int | None = None) -> list[dict[str, Any]]:
        return review.resource_maps(cfg.db_path, item_id, region)

    @app.get("/api/review/maps/{map_id}/cells")
    def review_map_cells(map_id: int) -> dict[str, Any]:
        return review.map_cells(cfg.db_path, map_id)

    @app.post("/api/review/maps/{map_id}/cells/{cell_id}/associate")
    def review_associate_cell(map_id: int, cell_id: int, body: CellAssociateRequest) -> dict[str, Any]:
        # Confirming a cell validates its gfx globally (gfx -> resource), not per cell.
        gfx = review.cell_gfx(cfg.db_path, map_id, cell_id)
        if gfx is None:
            raise HTTPException(400, f"no interactive gfx on cell {cell_id} of map {map_id}")
        return mapping.validate(cfg.db_path, cfg, gfx, body.item_id, body.notes, 1.0)

    # ---- static content ---------------------------------------------------------
    icons_dir = cfg.db_path.parent / "maps"
    if icons_dir.exists():
        app.mount("/maps", StaticFiles(directory=icons_dir), name="maps")
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")
    return app
