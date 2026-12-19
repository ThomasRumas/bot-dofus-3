"""Tests for the one-map harvest loop (halo -> hover -> OCR -> match -> click)."""

from __future__ import annotations

from PIL import Image, ImageDraw

from bot_dofus_3.services.harvest import HarvestConfig, HarvestRunner, classify_tooltip
from bot_dofus_3.services.map_resources import ResourceSummary

GREEN = (40, 90, 40)


class FakeClient:
    """Records the client actions the harvest loop performs."""

    def __init__(self) -> None:
        self.key_downs: list[str] = []
        self.key_ups: list[str] = []
        self.hovered: list[tuple[int, int]] = []
        self.clicked: list[tuple[int, int]] = []
        #: Ordered record of every action, to assert what happens while Y is held.
        self.events: list[str] = []

    def key_down(self, key: str) -> None:
        self.key_downs.append(key)
        self.events.append(f"down:{key}")

    def key_up(self, key: str) -> None:
        self.key_ups.append(key)
        self.events.append(f"up:{key}")

    def hover(self, x: int, y: int) -> tuple[int, int]:
        self.hovered.append((x, y))
        self.events.append(f"hover:{(x, y)}")
        return (x, y)

    def click(self, x: int, y: int) -> tuple[int, int]:
        self.clicked.append((x, y))
        self.events.append(f"click:{(x, y)}")
        return (x, y)


class FakeDb:
    """Returns one harvest resource (Blé / Wheat) for the configured map."""

    def get_resource_summary(self, x: int, y: int) -> list[ResourceSummary]:
        return [ResourceSummary(item_id=289, name_en="Wheat", name_fr="Blé", cells=(0,))]


def _halo_image() -> Image.Image:
    img = Image.new("RGB", (400, 300), GREEN)
    ImageDraw.Draw(img).rectangle([100, 100, 140, 140], fill=(255, 255, 255))
    return img


def _config(**overrides: object) -> HarvestConfig:
    base: dict[str, object] = {
        "map_x": 6,
        "map_y": -29,
        "db_path": "fake",
        "timeout": (0, 0),
        "hover_wait": 0.0,
    }
    base.update(overrides)
    return HarvestConfig(**base)  # type: ignore[arg-type]


def test_classify_tooltip() -> None:
    names = {"ble", "orge"}
    assert classify_tooltip("ble faucher", names) == "available"
    assert classify_tooltip("ble epuise", names) == "depleted"  # depleted wins
    assert classify_tooltip("orge epuise", names) == "depleted"
    assert classify_tooltip("npc porte", names) == "other"


def test_runner_harvests_available_then_stops() -> None:
    client = FakeClient()
    img = _halo_image()
    texts = iter(["Blé\n+0% XP\nFaucher", "Blé\nEpuisé"])
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(),
        ocr=lambda image, lang, near=None: next(texts),
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"harvested": 1, "rounds": 2}
    assert client.key_downs == ["y", "y"]
    assert client.key_ups == ["y", "y"]
    assert client.clicked == [(120, 120)]
    assert client.hovered == [(120, 120), (120, 120)]


def test_runner_stops_when_no_halos() -> None:
    client = FakeClient()
    img = Image.new("RGB", (400, 300), GREEN)  # no white halos
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(),
        ocr=lambda image, lang, near=None: "ble faucher",
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"harvested": 0, "rounds": 1}
    assert client.clicked == []


def test_runner_respects_max_rounds() -> None:
    client = FakeClient()
    img = _halo_image()
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(max_rounds=2),
        ocr=lambda image, lang, near=None: "Blé Faucher",  # always available
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"harvested": 2, "rounds": 2}
    assert len(client.clicked) == 2


def test_runner_skips_unmatched_tooltip() -> None:
    client = FakeClient()
    img = _halo_image()
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(),
        ocr=lambda image, lang, near=None: "Porte",  # matches no resource name
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"harvested": 0, "rounds": 1}
    assert client.clicked == []


def test_click_happens_while_y_is_held() -> None:
    # The harvest click must land between key_down("y") and key_up("y"):
    # halos and the harvest cursor only exist while Y is held.
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: _halo_image(),
        db=FakeDb(),
        config=_config(max_rounds=1),
        ocr=lambda image, lang, near=None: "Blé Faucher",  # always available
        sleep=lambda _s: None,
    )
    runner.run()
    assert client.events[0] == "down:y"
    assert client.events[-1] == "up:y"
    assert client.clicked == [(120, 120)]
    assert client.events.index("click:(120, 120)") < len(client.events) - 1
