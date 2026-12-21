"""Route modules: one per API area.

Every router is created through :func:`create_api_router` — the single factory
that applies the mount prefix and tag metadata (http-api rule 003). The API
surface is fixed at ``/api/...`` (no versioning); the prefix and tags travel
with the router and ``create_app`` mounts the routers as-is.
"""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import APIRouter

__all__ = ["create_api_router"]


def create_api_router(*, prefix: str, tags: Sequence[str]) -> APIRouter:
    """Create an API router carrying its mount prefix and tag metadata."""
    return APIRouter(prefix=prefix, tags=list(tags))
