"""Dependency wiring: ``Annotated`` aliases over the app container.

Collaborators are ports wired in ``bootstrap.py`` and stored on ``app.state`` by
the app factory; route signatures use the aliases only — never concrete
adapters, never per-call settings resolution.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from bot_dofus_3.application.ports import DofusMaps, StudioStore
from bot_dofus_3.application.runs import HarvestRunControl

__all__ = [
    "DofusMapsDep",
    "RunControlDep",
    "StudioStoreDep",
    "get_dofus_maps",
    "get_run_control",
    "get_studio_store",
]


def get_studio_store(request: Request) -> StudioStore:
    """Framework boundary; reads the port from the app container."""
    return request.app.state.studio_store


def get_dofus_maps(request: Request) -> DofusMaps:
    """Framework boundary; reads the port from the app container."""
    return request.app.state.dofus_maps


def get_run_control(request: Request) -> HarvestRunControl:
    """Framework boundary; reads the run controller from the app container."""
    return request.app.state.runs


StudioStoreDep = Annotated[StudioStore, Depends(get_studio_store)]
DofusMapsDep = Annotated[DofusMaps, Depends(get_dofus_maps)]
RunControlDep = Annotated[HarvestRunControl, Depends(get_run_control)]
