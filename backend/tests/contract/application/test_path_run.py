"""Tests for feature 016: the autonomous path run (runner + request boundary).

Runner-level tests drive :class:`PathRunner` directly with fake clients (the
test_harvest/test_farm pattern — no pyautogui, no real window, no live game);
the request boundary is pinned with a hypothesis property (testing-strategy
rule 002: untrusted-input mapping) — the API contract tests live in
``test_bot_api.py``.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from bot_dofus_3.application.harvest import HarvestConfig
from bot_dofus_3.application.path_run import PathRunConfig, PathRunner, PathRunStep
from bot_dofus_3.domain.errors import InvalidPathStep
from bot_dofus_3.domain.movement import Direction
from bot_dofus_3.presentation.http.schemas import PathRunStartRequest

# --------------------------------------------------------------------- fakes


class FakeMoveClient:
    """Records the sequence of move(direction) calls (test_farm pattern)."""

    def __init__(self) -> None:
        self.moves: list[Direction] = []

    def move(self, direction: Direction) -> None:
        self.moves.append(direction)


class StopFlag:
    """The cooperative stop seam: a callable tests flip between checkpoints."""

    def __init__(self, value: bool = False) -> None:
        self.value = value

    def __call__(self) -> bool:
        return self.value

    def trip(self) -> None:
        self.value = True


class _FakeHarvestRunner:
    """Stands in for a per-map HarvestRunner: returns a canned result."""

    def __init__(
        self,
        config: HarvestConfig,
        result: dict[str, int],
        on_map: Callable[[HarvestConfig], None] | None,
    ) -> None:
        self.config = config
        self._result = result
        self._on_map = on_map

    def run(self) -> dict[str, int]:
        if self._on_map is not None:
            self._on_map(self.config)
        return dict(self._result)


class FakeHarvestFactory:
    """The harvest-factory seam: records every built config + stop signal.

    ``on_map`` (optional) is called with the config after each map's harvest,
    so tests can land the stop signal between maps.
    """

    def __init__(
        self,
        results: dict[tuple[int, int], dict[str, int]] | None = None,
        on_map: Callable[[HarvestConfig], None] | None = None,
    ) -> None:
        self.configs: list[HarvestConfig] = []
        self.stop_signals: list[Callable[[], bool]] = []
        self._results = results or {}
        self._on_map = on_map

    def __call__(
        self, config: HarvestConfig, should_stop: Callable[[], bool]
    ) -> _FakeHarvestRunner:
        self.configs.append(config)
        self.stop_signals.append(should_stop)
        result = self._results.get(
            (config.map_x, config.map_y), {"available": 0, "harvested": 0, "rounds": 0}
        )
        return _FakeHarvestRunner(config, result, self._on_map)


def _step(
    map_id: int,
    pos: tuple[int, int],
    direction: Direction | None,
    world_map: int | None = None,
    item_ids: list[int] | None = None,
) -> PathRunStep:
    return PathRunStep(
        map_id=map_id,
        pos_x=pos[0],
        pos_y=pos[1],
        direction=direction,
        world_map=world_map,
        item_ids=item_ids,
    )


def _runner(
    steps: list[PathRunStep],
    move_client: FakeMoveClient,
    harvest_factory: FakeHarvestFactory,
    **overrides: Any,
) -> PathRunner:
    kwargs: dict[str, Any] = {
        "config": PathRunConfig(steps=steps, db_path="fake"),
        "move_client": move_client,
        "harvest_factory": harvest_factory,
        "sleep": lambda _d: None,
        "rng": random.Random(1),
    }
    kwargs.update(overrides)
    return PathRunner(**kwargs)


# ------------------------------------------------------- AC-2 / AC-6 / EC-7


def test_per_map_harvest_reuses_intersection_and_aggregates() -> None:
    # AC-2 + AC-6 + EC-7: each map is harvested through the factory seam with
    # the GLOBAL selection (the intersection with the map's resources is
    # HarvestRunner's job); a transit map contributes zero rounds and the run
    # continues; the result is the componentwise sum.
    factory = FakeHarvestFactory(
        results={
            (6, -29): {"available": 2, "harvested": 1, "rounds": 1},
            (6, -28): {"available": 1, "harvested": 1, "rounds": 1},
            (5, -28): {"available": 0, "harvested": 0, "rounds": 0},  # transit map
        }
    )
    client = FakeMoveClient()
    runner = _runner(
        [
            _step(10, (6, -29), Direction.SOUTH),
            _step(11, (6, -28), Direction.WEST),
            _step(12, (5, -28), None),
        ],
        client,
        factory,
        config=PathRunConfig(
            steps=[
                _step(10, (6, -29), Direction.SOUTH),
                _step(11, (6, -28), Direction.WEST),
                _step(12, (5, -28), None),
            ],
            db_path="fake",
            item_ids=[289, 400],
        ),
    )
    result = runner.run()

    assert result == {"available": 3, "harvested": 2, "rounds": 2}
    assert [(c.map_x, c.map_y) for c in factory.configs] == [(6, -29), (6, -28), (5, -28)]
    assert all(c.db_path == "fake" for c in factory.configs)
    assert all(c.item_ids == [289, 400] for c in factory.configs)


def test_transition_without_selected_resource_skips_harvest() -> None:
    steps = [
        _step(10, (0, 0), Direction.EAST, item_ids=[500]),
        _step(11, (1, 0), Direction.SOUTH, item_ids=[]),
        _step(12, (1, 1), None, item_ids=[500]),
    ]
    factory = FakeHarvestFactory(
        results={
            (0, 0): {"available": 1, "harvested": 1, "rounds": 1},
            (1, 1): {"available": 2, "harvested": 2, "rounds": 2},
        }
    )
    client = FakeMoveClient()
    runner = _runner(
        steps,
        client,
        factory,
        config=PathRunConfig(steps=steps, db_path="fake", item_ids=[500]),
    )

    result = runner.run()

    assert result == {"available": 3, "harvested": 3, "rounds": 3}
    assert [(c.map_x, c.map_y) for c in factory.configs] == [(0, 0), (1, 1)]
    assert client.moves == [Direction.EAST, Direction.SOUTH]


def test_world_map_threads_to_each_maps_harvest_config() -> None:
    # AC-5: the step's world_map reaches every per-map HarvestConfig — the
    # harvest runner narrows its database lookups with it (shared coordinates
    # exist in several worlds; without it the discovery pass would scan and
    # record against the wrong world's cells).
    factory = FakeHarvestFactory()
    runner = _runner(
        [
            _step(10, (6, -29), Direction.SOUTH, world_map=1),
            _step(11, (6, -28), None, world_map=2),
        ],
        FakeMoveClient(),
        factory,
    )
    runner.run()

    assert [(c.map_x, c.map_y, c.world_map) for c in factory.configs] == [
        (6, -29, 1),
        (6, -28, 2),
    ]


# ----------------------------------------------------------------------- AC-3


def test_replays_exact_direction_sequence_with_delay() -> None:
    # AC-3 + EC-8: N steps -> exactly N-1 moves in path order (the exact
    # cardinal directions carried by the steps, none after the last), each
    # followed by one seeded-rng sleep within the configured bounds; the
    # move count proves the single pass (no occurrences loop).
    sleeps: list[float] = []
    client = FakeMoveClient()
    runner = _runner(
        [
            _step(1, (0, 0), Direction.NORTH),
            _step(2, (0, -1), Direction.EAST),
            _step(3, (1, -1), Direction.SOUTH),
            _step(4, (1, 0), None),
        ],
        client,
        FakeHarvestFactory(),
        sleep=sleeps.append,
        rng=random.Random(42),
        config=PathRunConfig(
            steps=[
                _step(1, (0, 0), Direction.NORTH),
                _step(2, (0, -1), Direction.EAST),
                _step(3, (1, -1), Direction.SOUTH),
                _step(4, (1, 0), None),
            ],
            db_path="fake",
            delay_seconds=(3, 10),
        ),
    )
    runner.run()

    assert client.moves == [Direction.NORTH, Direction.EAST, Direction.SOUTH]
    assert len(sleeps) == 3
    assert all(3 <= delay <= 10 for delay in sleeps)


# ------------------------------------------------------------------------- AC-4


def test_stop_between_maps_halts_before_next_map() -> None:
    # AC-4: the stop lands right after map 1's harvest -> the between-maps
    # checkpoint halts the pass: map 2 is never harvested, no further moves,
    # partial totals only.
    flag = StopFlag()
    factory = FakeHarvestFactory(
        results={(6, -29): {"available": 1, "harvested": 1, "rounds": 1}},
        on_map=lambda _config: flag.trip(),
    )
    client = FakeMoveClient()
    runner = _runner(
        [_step(10, (6, -29), Direction.SOUTH), _step(11, (6, -28), None)],
        client,
        factory,
        should_stop=flag,
    )
    result = runner.run()

    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert client.moves == []
    assert len(factory.configs) == 1


def test_stop_during_delay_breaks_before_next_map() -> None:
    # EC-5: the inter-map delay is not interruptible (farm_example mechanics);
    # the stop lands during it and the pass breaks before the next map's
    # harvest — the move already issued is the last one.
    flag = StopFlag()
    client = FakeMoveClient()
    factory = FakeHarvestFactory()
    runner = _runner(
        [_step(1, (0, 0), Direction.NORTH), _step(2, (0, -1), None)],
        client,
        factory,
        sleep=lambda _d: flag.trip(),
        should_stop=flag,
    )
    result = runner.run()

    assert client.moves == [Direction.NORTH]
    assert len(factory.configs) == 1
    assert result == {"available": 0, "harvested": 0, "rounds": 0}


def test_stop_before_first_map_harvests_nothing() -> None:
    # EC-6: stop before the first map -> zero harvests, zero moves, zeroed totals.
    client = FakeMoveClient()
    factory = FakeHarvestFactory()
    runner = _runner(
        [_step(1, (0, 0), None)],
        client,
        factory,
        should_stop=StopFlag(value=True),
    )
    result = runner.run()

    assert result == {"available": 0, "harvested": 0, "rounds": 0}
    assert client.moves == []
    assert factory.configs == []


def test_stop_signal_is_passed_through_to_each_map() -> None:
    # AC-4: the same cooperative stop callable reaches every per-map
    # HarvestRunner — the between-cells checkpoints are the harvest runner's.
    flag = StopFlag()
    factory = FakeHarvestFactory()
    runner = _runner(
        [_step(1, (0, 0), Direction.NORTH), _step(2, (0, -1), None)],
        FakeMoveClient(),
        factory,
        should_stop=flag,
    )
    runner.run()

    assert len(factory.stop_signals) == 2
    assert all(signal is flag for signal in factory.stop_signals)


# -------------------------------------------------------------------------- EC-4


def test_non_last_step_without_direction_raises() -> None:
    # EC-4: a non-last step carrying no direction cannot be replayed ->
    # InvalidPathStep (the run controller surfaces it as the error state).
    runner = _runner(
        [_step(1, (0, 0), None), _step(2, (0, -1), Direction.NORTH)],
        FakeMoveClient(),
        FakeHarvestFactory(),
    )
    with pytest.raises(InvalidPathStep):
        runner.run()


# -------------------------------------------------------------------------- AC-5


def test_on_progress_called_per_map_in_order() -> None:
    # AC-5: the progress callback fires once per map, 0-based index, in path
    # order, before the map's harvest.
    seen: list[tuple[int, int]] = []
    runner = _runner(
        [
            _step(1, (0, 0), Direction.NORTH),
            _step(2, (1, 0), Direction.NORTH),
            _step(3, (1, -1), None),
        ],
        FakeMoveClient(),
        FakeHarvestFactory(),
        on_progress=lambda index, step: seen.append((index, step.map_id)),
    )
    runner.run()

    assert seen == [(0, 1), (1, 2), (2, 3)]


# ------------------------------------------------- AC-9 / EC-1 / EC-2 (boundary)


def _wire_step(map_id: int) -> dict[str, Any]:
    return {
        "map_id": map_id,
        "world_map": 1,
        "pos_x": map_id,
        "pos_y": -map_id,
        "item_ids": [map_id],
        "direction": "north",
    }


@st.composite
def _valid_paths(draw: st.DrawFn, max_steps: int = 30) -> list[dict[str, Any]]:
    count = draw(st.integers(min_value=1, max_value=max_steps))
    return [
        {
            "map_id": draw(st.integers(min_value=1, max_value=10**6)),
            "world_map": 1,
            "pos_x": draw(st.integers(min_value=-1000, max_value=1000)),
            "pos_y": draw(st.integers(min_value=-1000, max_value=1000)),
            "item_ids": draw(st.lists(st.integers(min_value=1, max_value=10**6), max_size=3)),
            # Feature 022: the flag only ever REDUCES the counted waypoints,
            # so any drawn combination of ≤30 entries stays valid.
            "is_waypoint": draw(st.booleans()),
            "direction": draw(st.sampled_from(["north", "south", "east", "west", None])),
        }
        for _ in range(count)
    ]


@given(steps=_valid_paths())
def test_valid_path_request_round_trips(steps: list[dict[str, Any]]) -> None:
    # AC-1 + rule 002: any path with ≤30 distinct harvest steps validates
    # (feature 021: the cap counts waypoints, not entries), and to_domain()
    # preserves every field (direction -> Direction, null kept on any step).
    request = PathRunStartRequest.model_validate({"path": steps})
    domain = request.to_domain()

    assert len(domain) == len(steps)
    for step, wire in zip(domain, steps, strict=True):
        assert step.map_id == wire["map_id"]
        assert step.world_map == wire["world_map"]
        assert step.pos_x == wire["pos_x"]
        assert step.pos_y == wire["pos_y"]
        assert step.direction == wire["direction"]
        assert step.item_ids == wire["item_ids"]


def test_empty_path_is_rejected() -> None:
    # EC-1: an empty path is a client mistake — rejected at the boundary.
    with pytest.raises(ValidationError):
        PathRunStartRequest.model_validate({"path": []})


@given(length=st.integers(min_value=31, max_value=60))
def test_over_cap_path_is_rejected(length: int) -> None:
    # EC-2: more than MAX_ROUTE_STEPS distinct harvest steps (the 021
    # generation cap mirrored) are rejected at the boundary. The wire steps
    # carry no is_waypoint flag: the True default keeps hand-crafted paths
    # counting every harvest entry — the feature 021 behavior (feature 022).
    with pytest.raises(ValidationError):
        PathRunStartRequest.model_validate({"path": [_wire_step(i) for i in range(length)]})


@given(length=st.integers(min_value=31, max_value=45))
def test_over_cap_flagged_waypoints_are_rejected(length: int) -> None:
    # AC-b (feature 022): the guardrail survives the flag — more than 30
    # distinct harvest maps explicitly marked is_waypoint=True are still
    # rejected (a genuinely over-cap hand-crafted path).
    with pytest.raises(ValidationError):
        PathRunStartRequest.model_validate(
            {"path": [{**_wire_step(i), "is_waypoint": True} for i in range(length)]}
        )


def test_pass_through_entries_are_not_planned_waypoints() -> None:
    # AC-a (feature 022): the generated subset-route shape 021 rejected — 35
    # distinct harvest maps, but only 30 are PLANNED waypoints (is_waypoint);
    # the other 5 are walk pass-throughs (bonus harvest). The cap counts
    # planned stops: accepted, and to_domain() keeps all 35 for the runner.
    path = []
    for i in range(35):
        step = _wire_step(i)
        step["is_waypoint"] = i < 30
        path.append(step)
    request = PathRunStartRequest.model_validate({"path": path})
    assert len(request.to_domain()) == 35


def test_transit_heavy_path_is_accepted() -> None:
    # EC-6 (feature 021): transit entries are not capped — a 60-entry walk
    # over 3 harvest steps validates and round-trips in full.
    path = [_wire_step(i) for i in range(58)] + [_wire_step(900), _wire_step(901)]
    for step in path[1:58]:
        step["item_ids"] = []
    request = PathRunStartRequest.model_validate({"path": path})
    assert len(request.to_domain()) == 60
