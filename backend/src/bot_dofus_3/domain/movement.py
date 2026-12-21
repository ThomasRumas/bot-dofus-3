"""Feature 006: movement data model.

Direction -> shortcut key-combo mapping for moving in the Dofus client.

This module is deliberately free of any pyautogui / window IO: it only models the
direction enum, the configurable in-memory shortcut map, and the pure logic that
resolves a direction to an ordered list of key presses. Executing the combo via
pyautogui belongs to the client service (feature 008).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum

__all__ = ["DEFAULT_BINDINGS", "Direction", "Map"]


class Direction(StrEnum):
    """Cardinal movement directions.

    Members are compared as their ``str`` value (e.g. ``Direction.NORTH == "north"``)
    while still behaving as an enum.
    """

    NORTH = "north"
    SOUTH = "south"
    WEST = "west"
    EAST = "east"


#: Default direction -> shortcut mappings, as ordered hotkey presses.
#: The modifier is listed first so the order matches pyautogui's hotkey input.
DEFAULT_BINDINGS: Mapping[Direction, tuple[str, ...]] = {
    Direction.NORTH: ("Alt", "Up"),
    Direction.SOUTH: ("Alt", "Down"),
    Direction.WEST: ("Alt", "Left"),
    Direction.EAST: ("Alt", "Right"),
}


class Map:
    """In-memory direction -> shortcut key-combo map.

    Seeds from :data:`DEFAULT_BINDINGS` and is fully overridable by the user. Combos
    are stored as immutable tuples in their original (hotkey) press order.
    """

    def __init__(self, bindings: Mapping[Direction, Sequence[str]] | None = None) -> None:
        self._bindings: dict[Direction, tuple[str, ...]] = {
            direction: tuple(keys) for direction, keys in DEFAULT_BINDINGS.items()
        }
        if bindings:
            for direction, keys in bindings.items():
                self.override(direction, keys)

    def keys_for(self, direction: Direction) -> tuple[str, ...]:
        """Return the ordered key presses for ``direction`` (hotkey order preserved)."""
        try:
            return self._bindings[direction]
        except KeyError as exc:
            raise KeyError(f"No shortcut bound for direction {direction.name}") from exc

    def override(self, direction: Direction, keys: Sequence[str]) -> None:
        """Rebind ``direction`` to a new ordered combo in-memory."""
        keys_tuple = tuple(keys)
        if not keys_tuple:
            raise ValueError(f"Shortcut for {direction.name} cannot be empty")
        self._bindings[direction] = keys_tuple

    def remove(self, direction: Direction) -> None:
        """Drop the binding for ``direction``; later ``keys_for`` raises ``KeyError``."""
        del self._bindings[direction]

    def bindings(self) -> dict[Direction, tuple[str, ...]]:
        """Return a defensive copy of the current direction -> combo mapping."""
        return {direction: tuple(keys) for direction, keys in self._bindings.items()}
