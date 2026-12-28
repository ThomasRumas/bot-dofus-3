"""Bot-control router: start, monitor and stop the harvest run (single-map or path)."""

from __future__ import annotations

from dataclasses import asdict

from bot_dofus_3.presentation.http.dependencies import RunControlDep
from bot_dofus_3.presentation.http.routes import create_api_router
from bot_dofus_3.presentation.http.schemas import (
    ErrorResponse,
    HarvestRunInfo,
    HarvestRunStartRequest,
    PathRunStartRequest,
)

router = create_api_router(prefix="/api/bot", tags=["bot"])


@router.post("/runs", responses={409: {"model": ErrorResponse}})
def start_harvest_run(
    body: HarvestRunStartRequest | PathRunStartRequest, runs: RunControlDep
) -> HarvestRunInfo:
    # The two request models are exclusive (extra="forbid"); the union body
    # validation picks the mode, the isinstance dispatch keeps both branches thin.
    if isinstance(body, PathRunStartRequest):
        return HarvestRunInfo.model_validate(
            asdict(runs.start_path(body.to_domain(), body.item_ids))
        )
    return HarvestRunInfo.model_validate(
        asdict(runs.start(body.map_x, body.map_y, body.item_ids))
    )


@router.get("/runs/current")
def harvest_run_status(runs: RunControlDep) -> HarvestRunInfo:
    return HarvestRunInfo.model_validate(asdict(runs.status()))


@router.post("/runs/stop", responses={409: {"model": ErrorResponse}})
def stop_harvest_run(runs: RunControlDep) -> HarvestRunInfo:
    return HarvestRunInfo.model_validate(asdict(runs.stop()))
