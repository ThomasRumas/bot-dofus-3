"""Tests for feature 013/014: farming loop (config loader + runner).

Validates the new JSON shape: a top-level ``name``, a ``start.map`` unwrapping to a
single ``FarmMap``, and each path step as ``{map: {x, y}, direction}``.
"""

from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from bot_dofus_3.application.farm import (
    FarmConfig,
    FarmMap,
    FarmRunner,
    FarmStep,
    load_farm_config,
)
from bot_dofus_3.domain.movement import Direction

# examples/ stays at the repo root: backend/tests/contract/application -> ... -> repo root.
FARM_EXAMPLE = Path(__file__).resolve().parents[4] / "examples" / "farm_example.json"


class FakeClient:
    """Records the sequence of move(direction) calls."""

    def __init__(self) -> None:
        self.moves: list[Direction] = []

    def move(self, direction: Direction) -> None:
        self.moves.append(direction)


class FakeLogger:
    """Records logged messages in order."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def log(self, message: str) -> str:
        self.messages.append(message)
        return message


class FakeWaiter:
    """No-op wait_for_start: returns "" and records the prompt."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.calls.append(prompt)
        return ""


def write_config(tmp_path: Path, **overrides) -> Path:
    """Write a farm config JSON in the new shape, filling defaults for omitted fields."""
    base = {
        "name": "entry",
        "start": {"map": {"x": 18126, "y": -18234}},
        "path": [
            {"map": {"x": 1, "y": 2}, "direction": "north"},
            {"map": {"x": 3, "y": 4}, "direction": "east"},
            {"map": {"x": 5, "y": 6}, "direction": "south"},
        ],
        "occurrences": 5,
        "delay_seconds": [1, 10],
    }
    base.update(overrides)
    path = tmp_path / "farm.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- AC-1


def test_load_valid_config(tmp_path):
    # AC-1: a valid config in the new shape parses name, start.map, path step maps,
    # directions, occurrences, and delay.
    config = load_farm_config(
        write_config(tmp_path, name="Farmer loop", start={"map": {"x": 6, "y": -29}})
    )
    assert isinstance(config, FarmConfig)
    assert config.name == "Farmer loop"
    assert config.start == FarmMap(6, -29)
    assert [s.map for s in config.path] == [
        FarmMap(1, 2),
        FarmMap(3, 4),
        FarmMap(5, 6),
    ]
    assert [s.direction for s in config.path] == [
        Direction.NORTH,
        Direction.EAST,
        Direction.SOUTH,
    ]
    assert config.occurrences == 5
    assert config.delay_seconds == (1, 10)


def test_load_defaults_occurrences_name_and_delay(tmp_path):
    # AC-3: occurrences/name/delay default when the keys are absent.
    base = {
        "start": {"map": {"x": 1, "y": 2}},
        "path": [{"map": {"x": 3, "y": 4}, "direction": "north"}],
    }
    path = tmp_path / "farm.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    config = load_farm_config(path)
    assert config.name == "Farm loop"
    assert config.occurrences == 1
    assert config.delay_seconds == (1, 10)


def test_load_example_file_valid():
    # AC-2: the shipped example JSON loads into a valid FarmConfig.
    assert FARM_EXAMPLE.is_file()
    config = load_farm_config(FARM_EXAMPLE)
    assert config.name == "Farmer loop"
    assert config.start == FarmMap(6, -29)
    assert [s.map for s in config.path] == [
        FarmMap(6, -28),
        FarmMap(6, -27),
        FarmMap(5, -27),
        FarmMap(5, -28),
        FarmMap(5, -29),
        FarmMap(6, -29),
    ]
    assert [s.direction for s in config.path] == [
        Direction.SOUTH,
        Direction.SOUTH,
        Direction.WEST,
        Direction.NORTH,
        Direction.NORTH,
        Direction.EAST,
    ]
    assert config.occurrences == 2
    assert config.delay_seconds == (3, 10)


def test_load_lowercases_direction_string(tmp_path):
    # EC-1: an upper-case direction string still parses.
    config = load_farm_config(
        write_config(tmp_path, path=[{"map": {"x": 1, "y": 2}, "direction": "NORTH"}])
    )
    assert config.path[0].direction == Direction.NORTH


# --------------------------------------------------------------------------- AC-2 / EC-2 / EC-3


@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"name": 123}, "name"),  # name not a string
        ({"start": None}, "start"),  # start missing
        ({"start": "not-an-object"}, "start"),  # start not object
        ({"start": {"map": None}}, "start"),  # start missing map
        ({"start": {"map": {"x": 1}}}, "start"),  # start.map missing y
        ({"start": {"map": {"y": 1}}}, "start"),  # start.map missing x
        ({"path": []}, "path"),  # empty path
        ({"path": "not-a-list"}, "path"),  # path not list
        ({"path": [{"map": {"x": 1, "y": 2}}]}, "direction"),  # step missing direction
        ({"path": [{"direction": "north"}]}, "map"),  # step missing map
        ({"path": [{"map": {"x": 1}, "direction": "north"}]}, "map"),  # step.map missing y
        ({"path": [{"map": {"y": 1}, "direction": "north"}]}, "map"),  # step.map missing x
        ({"path": [{"map": {"x": 1, "y": 2}, "direction": "northeast"}]}, "direction"),  # invalid
        ({"occurrences": 0}, "occurrences"),  # occurrences < 1
        ({"occurrences": -3}, "occurrences"),  # negative occurrences
        ({"delay_seconds": [10, 1]}, "delay_seconds"),  # min > max
        ({"delay_seconds": [1]}, "delay_seconds"),  # wrong length
        ({"delay_seconds": "1,10"}, "delay_seconds"),  # not list/tuple
        ({"delay_seconds": ["1", "10"]}, "delay_seconds"),  # non-int entries
    ],
)
def test_load_invalid_raises_value_error(tmp_path, overrides, needle):
    # AC-2 + EC-2 + EC-3: malformed configs raise ValueError naming the offending field.
    with pytest.raises(ValueError) as exc:
        load_farm_config(write_config(tmp_path, **overrides))
    assert needle in str(exc.value)


def test_load_missing_file_raises_file_not_found():
    # AC-3: a non-existent path raises FileNotFoundError.
    with pytest.raises(FileNotFoundError):
        load_farm_config(Path("/definitely/not/here/farm.json"))


# --------------------------------------------------------------------------- AC-4


def test_run_wires_handoff_then_replays_path():
    # AC-4: run() hands off once, replays the path per occurrence, logs, sleeps in-range,
    # and returns the occurrence/move summary.
    occ = 4
    name = "Farmer loop"
    sleep_calls: list[float] = []
    logger = FakeLogger()
    waiter = FakeWaiter()
    rng = random.Random(42)
    client = FakeClient()

    config = FarmConfig(
        name=name,
        start=FarmMap(10, 20),
        path=[
            FarmStep(FarmMap(1, 2), Direction.NORTH),
            FarmStep(FarmMap(3, 4), Direction.SOUTH),
        ],
        occurrences=occ,
        delay_seconds=(1, 10),
    )
    runner = FarmRunner(
        client=client,
        config=config,
        sleep=sleep_calls.append,
        rng=rng,
        logger=logger,
        wait_for_start=waiter,
    )
    result = runner.run()

    # Handoff: wait_for_start called exactly once.
    assert len(waiter.calls) == 1

    # One move per (occurrences * len(path)), in the direction sequence repeated.
    expected_moves = [Direction.NORTH, Direction.SOUTH] * occ
    assert client.moves == expected_moves

    # Sleep values strictly within the configured delay range.
    assert len(sleep_calls) == occ * 2
    assert all(1 <= d <= 10 for d in sleep_calls)

    # Start line, iteration logs for each occurrence (1..occ), plus completion line.
    assert logger.messages[0].startswith(f"Farm loop {name} starting at dofus map")
    for iteration in range(1, occ + 1):
        assert any(f"Start of loop iteration {iteration}" in m for m in logger.messages)
    assert any(
        f"Farm loop {name} complete" in m
        and f"{occ} occurrence(s)" in m
        and f"{occ * 2} move(s)" in m
        for m in logger.messages
    )

    assert result == {"occurrences": occ, "moves": occ * 2}


def test_run_refocuses_before_every_occurrence():
    # AC-4 (focus): the terminal Enter handoff steals keyboard focus, so run()
    # re-focuses Dofus once per occurrence — each focus lands after wait_for_start and
    # before that occurrence's moves, in `wait -> (focus -> moves)` order per occurrence.
    occ = 3
    events: list[str] = []
    waiter_calls: list[str] = []

    class RecordingClient:
        def __init__(self) -> None:
            self.events = events

        def move(self, direction) -> None:
            self.events.append("move")

    def waiter(_prompt: str) -> str:
        waiter_calls.append(_prompt)
        events.append("wait")
        return ""

    def focus() -> None:
        events.append("focus")

    client = RecordingClient()
    config = FarmConfig(
        name="Refocus loop",
        start=FarmMap(10, 20),
        path=[
            FarmStep(FarmMap(1, 2), Direction.NORTH),
            FarmStep(FarmMap(3, 4), Direction.SOUTH),
        ],
        occurrences=occ,
        delay_seconds=(1, 10),
    )
    runner = FarmRunner(
        client=client,
        config=config,
        sleep=lambda _d: None,
        rng=random.Random(42),
        wait_for_start=waiter,
        focus=focus,
    )
    runner.run()

    assert waiter_calls == [
        "Play the first map manually, then press Enter to let the bot run the loop..."
    ]
    # One focus per occurrence, each right before that occurrence's moves.
    assert events == ["wait"] + ["focus", "move", "move"] * occ
    # AC-4: a single occurrence replays the path exactly once.
    client = FakeClient()
    runner = FarmRunner(
        client=client,
        config=FarmConfig(
            name="s",
            start=FarmMap(1, 2),
            path=[FarmStep(FarmMap(3, 4), Direction.EAST)],
            occurrences=1,
        ),
        sleep=lambda _d: None,
        rng=random.Random(42),
        wait_for_start=FakeWaiter(),
    )
    assert runner.run() == {"occurrences": 1, "moves": 1}
    assert client.moves == [Direction.EAST]


def test_run_no_logger_does_not_crash():
    # AC-4: a runner with no logger still runs (logger is optional).
    client = FakeClient()
    runner = FarmRunner(
        client=client,
        config=FarmConfig(
            name="s",
            start=FarmMap(1, 2),
            path=[FarmStep(FarmMap(3, 4), Direction.WEST)],
            occurrences=2,
        ),
        sleep=lambda _d: None,
        rng=random.Random(42),
        wait_for_start=FakeWaiter(),
    )
    assert runner.run() == {"occurrences": 2, "moves": 2}
    assert client.moves == [Direction.WEST, Direction.WEST]


# --------------------------------------------------------------------------- properties (rule 002)

# load_farm_config parses an untrusted JSON file: the accept side pins the
# round-trip over generated valid payloads, the reject side over generated
# single-field corruptions — every corruption must raise ValueError.

_COORD = st.integers(min_value=-100_000, max_value=100_000)
_DIRECTION = st.sampled_from(["north", "NORTH", "South", "east", "WEST"])


@st.composite
def _valid_farm_payload(draw: st.DrawFn) -> dict[str, Any]:
    lo = draw(st.integers(min_value=0, max_value=50))
    hi = draw(st.integers(min_value=lo, max_value=100))
    return {
        "name": draw(st.text(max_size=20)),
        "start": {"map": {"x": draw(_COORD), "y": draw(_COORD)}},
        "path": draw(
            st.lists(
                st.fixed_dictionaries(
                    {
                        "map": st.fixed_dictionaries({"x": _COORD, "y": _COORD}),
                        "direction": _DIRECTION,
                    }
                ),
                min_size=1,
                max_size=5,
            )
        ),
        "occurrences": draw(st.integers(min_value=1, max_value=100)),
        "delay_seconds": [lo, hi],
    }


_CORRUPTIONS = [
    lambda p: {**p, "name": 123},
    lambda p: {**p, "name": ["not", "a", "string"]},
    lambda p: {**p, "start": None},
    lambda p: {**p, "start": "not-an-object"},
    lambda p: {**p, "start": {"map": {"x": 1}}},  # y missing
    lambda p: {**p, "start": {"map": None}},
    lambda p: {**p, "path": []},
    lambda p: {**p, "path": "north"},
    lambda p: {**p, "path": [123]},
    lambda p: {**p, "path": [{"map": {"x": 1, "y": 2}}]},  # direction missing
    lambda p: {**p, "path": [{"map": {"x": 1, "y": 2}, "direction": "up"}]},
    lambda p: {**p, "path": [{"map": {"x": 1}, "direction": "north"}]},  # y missing
    lambda p: {**p, "occurrences": 0},
    lambda p: {**p, "occurrences": -1},
    lambda p: {**p, "occurrences": "3"},
    lambda p: {**p, "occurrences": 2.5},
    lambda p: {**p, "delay_seconds": [5, 1]},  # min > max
    lambda p: {**p, "delay_seconds": [1]},  # wrong length
    lambda p: {**p, "delay_seconds": ["1", "2"]},  # non-integers
    lambda p: {**p, "delay_seconds": 5},  # not a list
    lambda p: {**p, "path": [{**p["path"][0], "direction": 123}]},
    lambda p: {**p, "path": [{**p["path"][0], "direction": None}]},
    lambda p: {**p, "start": {"map": {"x": None, "y": 1}}},
    lambda p: {**p, "path": [{**p["path"][0], "map": {"x": None, "y": 1}}]},
]


@given(payload=_valid_farm_payload())
def test_load_accepts_every_generated_valid_payload(payload):
    # One temp dir per example: hypothesis does not reset function-scoped fixtures.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "farm.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        config = load_farm_config(path)
    assert config.name == payload["name"]
    assert config.start == FarmMap(payload["start"]["map"]["x"], payload["start"]["map"]["y"])
    assert [(s.map.x, s.map.y, s.direction) for s in config.path] == [
        (step["map"]["x"], step["map"]["y"], Direction(step["direction"].lower()))
        for step in payload["path"]
    ]
    assert config.occurrences == payload["occurrences"]
    assert config.delay_seconds == tuple(payload["delay_seconds"])


@given(payload=_valid_farm_payload(), corrupt=st.sampled_from(_CORRUPTIONS))
def test_load_rejects_every_generated_corruption(payload, corrupt):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "farm.json"
        path.write_text(json.dumps(corrupt(payload)), encoding="utf-8")
        with pytest.raises(ValueError):
            load_farm_config(path)


@pytest.mark.parametrize("raw", ['[1, 2, 3]', '"text"', "42", "null", "true", "3.5"])
def test_load_rejects_non_object_top_level(tmp_path, raw) -> None:
    # A top-level array/string/number is not a dict corruption, so it cannot go
    # through _CORRUPTIONS; the loader must still answer ValueError, never
    # AttributeError from data.get.
    path = tmp_path / "farm.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        load_farm_config(path)
