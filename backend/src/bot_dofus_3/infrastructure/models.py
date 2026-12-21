"""Declarative models for the bot-owned tables (feature 007).

These are the tables the bot creates and writes. The C#-extracted client tables
(``maps``, ``interactions``, ``farm_cells``, ``resource_subarea_counts``, the
``resources`` view, ``i18n``, ``area``, …) are NOT modelled here and stay raw
SQL — their columns are dynamic per extraction. ``ensure_schema`` /
``ensure_manual_schema`` create these tables with ``Base.metadata.create_all``
(``CREATE TABLE IF NOT EXISTS`` semantics); column order, types and defaults
mirror the original hand-written DDL, including positional-INSERT compatibility.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.dialects.sqlite import INTEGER, REAL, TEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

__all__ = [
    "Base",
    "CellOverride",
    "GfxManualAssociation",
    "GfxMappingConflict",
    "GfxMappingHistory",
    "GfxObservation",
    "GfxOverride",
    "GfxResourceCandidate",
    "GfxResourceMapping",
]


class Base(DeclarativeBase):
    """Declarative base for the bot-owned tables only."""


class GfxObservation(Base):
    """One piece of evidence linking a gfx to a resource, with its provenance."""

    __tablename__ = "gfx_observations"

    source: Mapped[str] = mapped_column(TEXT, primary_key=True)
    coord: Mapped[str] = mapped_column(TEXT, primary_key=True)
    # map_id is NOT part of the old primary key: dungeon rooms share coordinates,
    # so the same (source, coord, cell, gfx, item) can appear under two map_ids
    map_id: Mapped[int] = mapped_column(INTEGER)
    cell_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    gfx_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    item_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    method: Mapped[str] = mapped_column(TEXT)
    exact: Mapped[int] = mapped_column(INTEGER)
    sub_area_id: Mapped[int] = mapped_column(INTEGER)


class GfxResourceCandidate(Base):
    """Aggregated evidence for one (gfx, item) pair."""

    __tablename__ = "gfx_resource_candidates"

    gfx_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    item_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    obs_count: Mapped[int] = mapped_column(INTEGER)
    maps: Mapped[int] = mapped_column(INTEGER)
    subzones: Mapped[int] = mapped_column(INTEGER)
    verified_count: Mapped[int] = mapped_column(INTEGER)
    share: Mapped[float] = mapped_column(REAL)


class GfxResourceMapping(Base):
    """The resolved global mapping for one gfx."""

    __tablename__ = "gfx_resource_mapping"

    gfx_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    item_id: Mapped[int | None] = mapped_column(INTEGER)
    status: Mapped[str] = mapped_column(TEXT)
    confidence: Mapped[float] = mapped_column(REAL)
    updated_at: Mapped[str] = mapped_column(TEXT)
    source: Mapped[str] = mapped_column(TEXT, server_default=text("'auto'"))


class GfxMappingConflict(Base):
    """One recorded contradiction between evidence sources."""

    __tablename__ = "gfx_mapping_conflicts"

    map_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    gfx_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    item_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    reason: Mapped[str] = mapped_column(TEXT, primary_key=True)


class GfxManualAssociation(Base):
    """One administrator decision (the studio's review workflow)."""

    __tablename__ = "gfx_manual_associations"

    gfx_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    item_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    decision: Mapped[str] = mapped_column(TEXT)  # VALIDATED / REJECTED / AMBIGUOUS
    confidence: Mapped[float] = mapped_column(REAL, server_default=text("1.0"))
    notes: Mapped[str] = mapped_column(TEXT, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(TEXT)
    updated_at: Mapped[str] = mapped_column(TEXT)


class GfxMappingHistory(Base):
    """The append-only audit trail of manual decisions."""

    __tablename__ = "gfx_mapping_history"
    __table_args__ = {"sqlite_autoincrement": True}  # noqa: RUF012 - SQLAlchemy convention

    id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    gfx_id: Mapped[int] = mapped_column(INTEGER)
    item_id: Mapped[int | None] = mapped_column(INTEGER)
    event: Mapped[str] = mapped_column(TEXT)  # validate / reject / ambiguous / remove
    old_item_id: Mapped[int | None] = mapped_column(INTEGER)
    old_status: Mapped[str | None] = mapped_column(TEXT)
    new_status: Mapped[str | None] = mapped_column(TEXT)
    source: Mapped[str] = mapped_column(TEXT)
    notes: Mapped[str] = mapped_column(TEXT, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(TEXT)


class GfxOverride(Base):
    """Hand labels: gfx -> resource confirmed without the game runtime."""

    __tablename__ = "gfx_overrides"

    gfx_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    item_id: Mapped[int] = mapped_column(INTEGER)


class CellOverride(Base):
    """What the bot confirmed in game: this cell holds this resource."""

    __tablename__ = "cell_overrides"

    map_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    cell_id: Mapped[int] = mapped_column(INTEGER, primary_key=True)
    gfx_id: Mapped[int | None] = mapped_column(INTEGER)
    item_id: Mapped[int | None] = mapped_column(INTEGER)
    source: Mapped[str | None] = mapped_column(TEXT)
