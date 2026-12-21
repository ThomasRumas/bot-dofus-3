"""Bot-control router: start, monitor and stop the single harvest run."""

from __future__ import annotations

from dataclasses import asdict

from bot_dofus_3.presentation.http.dependencies import RunControlDep
from bot_dofus_3.presentation.http.routes import create_api_router
from bot_dofus_3.presentation.http.schemas import HarvestRunInfo, HarvestRunStartRequest

router = create_api_router(prefix="/api/bot", tags=["bot"])


@router.post("/runs")
def start_harvest_run(body: HarvestRunStartRequest, runs: RunControlDep) -> HarvestRunInfo:
    return HarvestRunInfo.model_validate(asdict(runs.start(body.map_x, body.map_y, body.item_ids)))


@router.get("/runs/current")
def harvest_run_status(runs: RunControlDep) -> HarvestRunInfo:
    return HarvestRunInfo.model_validate(asdict(runs.status()))


@router.post("/runs/stop")
def stop_harvest_run(runs: RunControlDep) -> HarvestRunInfo:
    return HarvestRunInfo.model_validate(asdict(runs.stop()))
