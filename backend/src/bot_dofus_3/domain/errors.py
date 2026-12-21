"""Domain error types: failures the use cases raise, translated once at the HTTP boundary."""

from __future__ import annotations

__all__ = [
    "CellGfxNotFound",
    "DomainError",
    "MapNotFound",
    "NoActiveRun",
    "RunAlreadyActive",
]


class DomainError(Exception):
    """Base class for domain failures; the presentation layer translates them to HTTP."""


class MapNotFound(DomainError):
    """No map sits at the requested world coordinate."""


class CellGfxNotFound(DomainError):
    """The cell holds no interactive gfx, so there is nothing to confirm."""


class RunAlreadyActive(DomainError):
    """A harvest run is already active; only one run drives the physical client."""


class NoActiveRun(DomainError):
    """No harvest run is active, so there is nothing to stop."""
