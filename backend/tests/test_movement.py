"""Tests for feature 006: movement data model (Direction + Map resolution)."""

from __future__ import annotations

import pytest

from bot_dofus_3.services.movement import (
    DEFAULT_BINDINGS,
    Direction,
    Map,
)


def test_default_bindings_all_directions():
    # AC-1: each direction resolves to its default combo.
    m = Map()
    assert m.keys_for(Direction.NORTH) == ("Alt", "Up")
    assert m.keys_for(Direction.SOUTH) == ("Alt", "Down")
    assert m.keys_for(Direction.WEST) == ("Alt", "Left")
    assert m.keys_for(Direction.EAST) == ("Alt", "Right")


def test_default_bindings_matches_constant():
    # AC-1: module constant agrees with a fresh map.
    assert Map().bindings() == dict(DEFAULT_BINDINGS)


@pytest.mark.parametrize(
    ("direction", "expected"),
    [
        (Direction.NORTH, ("Alt", "Up")),
        (Direction.SOUTH, ("Alt", "Down")),
        (Direction.WEST, ("Alt", "Left")),
        (Direction.EAST, ("Alt", "Right")),
    ],
)
def test_combo_preserves_hotkey_order(direction, expected):
    # AC-2: result is an ordered sequence, not a set (Alt must precede the arrow).
    result = Map().keys_for(direction)
    assert list(result) == list(expected)
    assert result[0] == "Alt"


def test_override_changes_only_one_direction():
    # AC-3: overriding one direction leaves the others on their defaults.
    m = Map()
    m.override(Direction.NORTH, ["W"])
    assert m.keys_for(Direction.NORTH) == ("W",)
    assert m.keys_for(Direction.SOUTH) == ("Alt", "Down")
    assert m.keys_for(Direction.WEST) == ("Alt", "Left")
    assert m.keys_for(Direction.EAST) == ("Alt", "Right")


def test_override_preserves_defaults_when_rebinding_existing():
    # AC-3: rebinding does not wipe other entries.
    m = Map()
    m.override(Direction.EAST, ["D"])
    assert m.keys_for(Direction.EAST) == ("D",)
    assert m.keys_for(Direction.NORTH) == ("Alt", "Up")


def test_custom_bindings_constructor():
    # AC-4: custom bindings replace the defaults.
    custom = {
        Direction.NORTH: ("i",),
        Direction.SOUTH: ("k",),
        Direction.WEST: ("j",),
        Direction.EAST: ("l",),
    }
    m = Map(bindings=custom)
    assert m.keys_for(Direction.NORTH) == ("i",)
    assert m.keys_for(Direction.WEST) == ("j",)


def test_custom_constructor_falls_back_for_unspecified_direction():
    # AC-4: only supplied directions change; the rest keep defaults.
    m = Map(bindings={Direction.NORTH: ("i",)})
    assert m.keys_for(Direction.NORTH) == ("i",)
    assert m.keys_for(Direction.EAST) == ("Alt", "Right")


def test_override_empty_raises_value_error():
    # EC-1: empty combo rejected; binding left unchanged.
    m = Map()
    with pytest.raises(ValueError):
        m.override(Direction.NORTH, [])
    assert m.keys_for(Direction.NORTH) == ("Alt", "Up")


def test_keys_for_missing_direction_raises_key_error():
    # EC-2: a direction absent from the map raises KeyError naming it.
    m = Map()
    m.remove(Direction.SOUTH)
    with pytest.raises(KeyError) as exc:
        m.keys_for(Direction.SOUTH)
    assert "SOUTH" in str(exc.value)


def test_bindings_returns_defensive_copy():
    # EC-3: mutating the returned mapping must not affect internal state.
    m = Map()
    snapshot = m.bindings()
    snapshot[Direction.NORTH] = ("HACKED",)
    snapshot.pop(Direction.SOUTH)
    assert m.keys_for(Direction.NORTH) == ("Alt", "Up")
    assert m.keys_for(Direction.SOUTH) == ("Alt", "Down")


def test_bindings_returns_tuples_not_lists():
    # Defensive copy keeps immutable, hashable combos.
    m = Map()
    for combo in m.bindings().values():
        assert isinstance(combo, tuple)


def test_direction_enum_members():
    # EC-4: exactly the four cardinal members, no extras.
    assert set(Direction) == {Direction.NORTH, Direction.SOUTH, Direction.WEST, Direction.EAST}


def test_direction_is_str_enum():
    # Direction compares equal to its lowercase string value.
    assert Direction.NORTH == "north"
