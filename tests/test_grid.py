"""Tests for the isometric cell <-> pixel mapper (services/grid.py)."""

from __future__ import annotations

import pytest

from bot_dofus_3.services.grid import CELLS, DofusGridMapper, ViewportConfig

RESOLUTIONS = [(1920, 1080), (1280, 720), (1024, 768), (800, 600)]


def test_round_trip_all_cells() -> None:
    for width, height in RESOLUTIONS:
        mapper = DofusGridMapper(ViewportConfig(width, height))
        for cell_id in range(CELLS):
            x, y = mapper.cell_to_pixel(cell_id)
            assert mapper.pixel_to_cell(x, y) == cell_id, f"{(width, height)} cell {cell_id}"


def test_quadrant_offsets_resolve_to_same_cell() -> None:
    # Off-center points a quarter of a cell out in each direction stay in the cell
    # and do not fall into a staggered neighbour.
    mapper = DofusGridMapper(ViewportConfig(1920, 1080))
    cell_id = 100  # odd row, mid column
    cx, cy = mapper.cell_to_pixel(cell_id)
    dx = 0.25 * mapper.w_map / 14.5
    dy = 0.25 * mapper.h_map / 20.5
    for x, y in [(cx, cy - dy), (cx, cy + dy), (cx - dx, cy), (cx + dx, cy)]:
        assert mapper.pixel_to_cell(x, y) == cell_id


def test_outside_playable_region_returns_none() -> None:
    mapper = DofusGridMapper(ViewportConfig(1920, 1080))
    for x, y in [
        (mapper.x0 - 1, mapper.y0),
        (mapper.x0 + mapper.w_map + 1, mapper.y0),
        (mapper.x0, mapper.y0 - 1),
        (mapper.x0, mapper.y0 + mapper.h_map + 1),
    ]:
        assert mapper.pixel_to_cell(x, y) is None


def test_cell_id_out_of_range_raises() -> None:
    mapper = DofusGridMapper(ViewportConfig(1920, 1080))
    with pytest.raises(ValueError):
        mapper.cell_to_pixel(-1)
    with pytest.raises(ValueError):
        mapper.cell_to_pixel(CELLS)


def test_invalid_viewport_config_raises() -> None:
    with pytest.raises(ValueError):
        ViewportConfig(0, 1080)
    with pytest.raises(ValueError):
        ViewportConfig(1920, 1080, title_bar_ratio=0.6, bottom_hud_ratio=0.6)
