"""Domain error types: failures the use cases raise, translated once at the HTTP boundary."""

from __future__ import annotations

__all__ = [
    "CellGfxNotFound",
    "DomainError",
    "InvalidPathStep",
    "MapNotFound",
    "NoActiveRun",
    "NoHarvestPositions",
    "RouteTooLong",
    "RunAlreadyActive",
    "UnreachableMaps",
]


class DomainError(Exception):
    """Base class for domain failures; the presentation layer translates them to HTTP."""


class InvalidPathStep(DomainError):
    """A non-last path step carries no movement direction, so it cannot be replayed."""


class MapNotFound(DomainError):
    """No map sits at the requested world coordinate."""


class CellGfxNotFound(DomainError):
    """The cell holds no interactive gfx, so there is nothing to confirm."""


class RunAlreadyActive(DomainError):
    """A harvest run is already active; only one run drives the physical client."""


class NoActiveRun(DomainError):
    """No harvest run is active, so there is nothing to stop."""


class NoHarvestPositions(DomainError):
    """None of the selected resources has a harvest position in the world."""


class RouteTooLong(DomainError):
    """Covering the selection needs more maps than the route cap allows."""


class UnreachableMaps(DomainError):
    """The target maps are disconnected in the world's adjacency graph."""
