"""One-map harvest loop: find halos, hover, OCR, match, click.

For a single map: hold ``Y`` to reveal the white interactive halos, hover each,
OCR the tooltip, and click when the resource name matches the map's harvest list
and the node is not depleted ("Epuisé"). Y stays held through the whole round —
the halos and the harvest cursor only exist while it is pressed. Clicking makes
the player walk over and harvest automatically — no adjacency or navigation
needed. A configurable timeout separates harvests.

The database is **read** (the map's harvest names) but not written yet; recording
runtime confirmations into ``cell_overrides`` is a later step.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image

from bot_dofus_3.services.halo import Halo, detect_halos
from bot_dofus_3.services.logger import Logger
from bot_dofus_3.services.map_resources import ResourceDatabase
from bot_dofus_3.services.ocr import find_tooltip_box, is_depleted, normalize_name, ocr_tooltip

__all__ = ["HarvestConfig", "HarvestRunner", "classify_tooltip"]


def classify_tooltip(normalized_text: str, names: set[str]) -> str:
    """Classify a normalised tooltip: ``depleted`` | ``available`` | ``other``.

    Depleted wins (a node marked "Epuisé" is never harvested); otherwise a
    resource-name match makes it harvestable. Pure — no IO.
    """
    if is_depleted(normalized_text):
        return "depleted"
    if any(name and name in normalized_text for name in names):
        return "available"
    return "other"


#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


@dataclass(frozen=True)
class HarvestConfig:
    """One-map harvest run parameters."""

    map_x: int
    map_y: int
    db_path: str
    #: Inter-harvest wait, in seconds (randomised between the two bounds).
    timeout: tuple[int, int] = (5, 10)
    #: tesseract language for the tooltip OCR.
    language: str = "fra"
    #: Halo detection: near-white brightness threshold and minimum cluster size.
    halo_threshold: int = 220
    halo_min_size: int = 30
    #: Pause after pressing Y, before capturing, so the halos can render.
    halo_wait: float = 0.3
    #: Pause after hovering, before re-capturing, so the tooltip can appear.
    hover_wait: float = 0.4
    #: Safety stop after this many scan rounds (None = until nothing harvestable).
    max_rounds: int | None = None
    #: When set, every hovered tooltip crop is saved here (PNG) for debugging.
    debug_dir: str | None = None


class HarvestRunner:
    """Drive one-map harvesting. Every side effect is injectable for tests."""

    def __init__(
        self,
        *,
        client: _HarvestClient,
        capture: Callable[[], Image.Image],
        db: ResourceDatabase,
        config: HarvestConfig,
        ocr: Callable[..., str] = ocr_tooltip,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random = _DEFAULT_RNG,
        logger: Logger | None = None,
    ) -> None:
        self._client = client
        self._capture = capture
        self._db = db
        self._config = config
        self._ocr = ocr
        self._sleep = sleep
        self._rng = rng
        self._logger = logger

    def _log(self, message: str) -> None:
        if self._logger is not None:
            self._logger.log(message)

    def _load_names(self) -> set[str]:
        """Normalised harvest resource names present on the configured map."""
        names: set[str] = set()
        for summary in self._db.get_resource_summary(self._config.map_x, self._config.map_y):
            for name in (summary.name_fr, summary.name_en):
                if name:
                    names.add(normalize_name(name))
        return names

    def _inspect(self, halo: Halo, names: set[str]) -> str:
        """Hover a halo and classify it: ``available`` | ``depleted`` | ``other``."""
        self._client.hover(halo.x, halo.y)
        self._sleep(self._config.hover_wait)
        image = self._capture()
        text = self._ocr(image, self._config.language, near=(halo.x, halo.y))
        verdict = classify_tooltip(normalize_name(text), names)
        self._log(f"halo ({halo.x},{halo.y}) verdict={verdict} ocr={text!r}")
        if self._config.debug_dir is not None:
            self._save_debug(image, halo)
        return verdict

    def _save_debug(self, image: Image.Image, halo: Halo) -> None:
        """Write the hovered tooltip box and the halo region to ``debug_dir``.

        The region crop is centred on the click point ``(halo.x, halo.y)`` so the
        sprite can be compared against where the bot actually clicks.
        """
        directory = Path(self._config.debug_dir or ".")
        directory.mkdir(parents=True, exist_ok=True)
        box = find_tooltip_box(image, near=(halo.x, halo.y))
        if box is not None:
            x0, y0, x1, y1 = box
            crop = image.crop((max(0, x0 - 4), max(0, y0 - 4), x1 + 5, y1 + 5))
            path = directory / f"halo_{halo.x}_{halo.y}_box.png"
        else:
            crop = image
            path = directory / f"halo_{halo.x}_{halo.y}_full.png"
        crop.save(path)
        self._log(f"saved debug {path}")

        # Region crop centred on the click point, to inspect sprite vs click spot.
        radius = 90
        width, height = image.size
        region = image.crop(
            (
                max(0, halo.x - radius),
                max(0, halo.y - radius),
                min(width, halo.x + radius),
                min(height, halo.y + radius),
            )
        )
        region_path = directory / f"halo_{halo.x}_{halo.y}_region.png"
        region.save(region_path)
        self._log(f"saved debug {region_path}")

    def run(self) -> dict[str, int]:
        """Scan, harvest the first available resource per round, repeat.

        Returns ``{"harvested": <n>, "rounds": <n>}``.
        """
        names = self._load_names()
        self._log(f"Harvest map ({self._config.map_x},{self._config.map_y}): {len(names)} resource names")
        harvested = 0
        rounds = 0
        while self._config.max_rounds is None or rounds < self._config.max_rounds:
            rounds += 1
            # Y is hold-to-reveal: the halos and the harvest cursor only exist
            # while the key is held, so keep it down through the whole round —
            # scan, hover, OCR and click — and release it in finally.
            self._client.key_down("y")
            try:
                self._sleep(self._config.halo_wait)
                image = self._capture()
                halos = detect_halos(image, self._config.halo_threshold, self._config.halo_min_size)
                harvested_one = False
                for halo in halos:
                    verdict = self._inspect(halo, names)
                    if verdict == "available":
                        self._log(f"Harvesting halo at ({halo.x},{halo.y})")
                        self._client.click(halo.x, halo.y)
                        harvested += 1
                        harvested_one = True
                        break
                if not harvested_one:
                    self._log("No available harvest resource found; stopping")
                    break
                self._sleep(self._rng.randint(*self._config.timeout))
            finally:
                self._client.key_up("y")
        return {"harvested": harvested, "rounds": rounds}


class _HarvestClient(Protocol):
    """Structural type: the client actions the harvest loop needs."""

    def key_down(self, key: str) -> None: ...

    def key_up(self, key: str) -> None: ...

    def hover(self, x: int, y: int) -> tuple[int, int]: ...

    def click(self, x: int, y: int) -> tuple[int, int]: ...
