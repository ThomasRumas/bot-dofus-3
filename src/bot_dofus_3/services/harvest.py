"""One-map harvest loop: find halos, hover, OCR, match, click.

For a single map: hold ``Y`` to reveal the white interactive halos, hover each,
OCR the tooltip, and click when the resource name matches the map's harvest list
or the "Faucher" button is present, and the node is not depleted ("Epuisé").
Y stays held through the whole round —
the halos and the harvest cursor only exist while it is pressed. Clicking makes
the player walk over and harvest automatically — no adjacency or navigation
needed. A configurable timeout separates harvests.

The database is read (the map's harvest names) and **written**: when a grid mapper is
supplied, each available halo whose cell resource is still unknown is OCR'd, resolved
to an item and recorded into ``cell_overrides``, fixing the map as the bot works.
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image

from bot_dofus_3.services.combat import detect_combat
from bot_dofus_3.services.grid import DofusGridMapper
from bot_dofus_3.services.halo import Halo, detect_halos
from bot_dofus_3.services.logger import Logger
from bot_dofus_3.services.map_resources import ResourceCell, ResourceSummary
from bot_dofus_3.services.ocr import find_tooltip_box, is_depleted, normalize_name, ocr_tooltip

__all__ = ["HarvestConfig", "HarvestRunner", "classify_tooltip"]


#: Normalised marker for the harvest action button ("Faucher"). It is present on
#: every harvestable node and survives OCR noise that drops the short, accented
#: resource name, so it is a reliable "can harvest" signal on its own.
HARVEST_TOKEN = "faucher"


def classify_tooltip(normalized_text: str, names: set[str]) -> str:
    """Classify a normalised tooltip: ``depleted`` | ``available`` | ``other``.

    Depleted wins (a node marked "Epuisé" is never harvested); otherwise a
    **whole-word** resource-name match or the "Faucher" harvest button makes it
    harvestable — a stray "ble" inside "garbled" must not count as a match.
    Pure — no IO.
    """
    if is_depleted(normalized_text):
        return "depleted"
    if any(
        name and re.search(rf"\b{re.escape(name)}\b", normalized_text) for name in names
    ) or re.search(rf"\b{re.escape(HARVEST_TOKEN)}\b", normalized_text):
        return "available"
    return "other"


#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


class _ResourceStore(Protocol):
    """Structural type: the database surface the harvest loop needs.

    ``ResourceDatabase`` satisfies it; test doubles can implement just this subset.
    """

    def get_map_resources(
        self, x: int, y: int, *, world_map: int | None = None
    ) -> list[ResourceCell]: ...

    def get_resource_summary(
        self, x: int, y: int, *, world_map: int | None = None
    ) -> list[ResourceSummary]: ...

    def mapping_of(self, gfx_id: int | None) -> tuple[int, str, float] | None: ...

    def resolved_resource(self, map_id: int, cell_id: int, gfx_id: int | None) -> int | None: ...

    def cell_resource(self, map_id: int, cell_id: int) -> int | None: ...

    def record_cell_resource(
        self, map_id: int, cell_id: int, gfx_id: int | None, item_id: int, source: str = "runtime"
    ) -> None: ...

    def resolve_item_id(self, normalized_text: str) -> int | None: ...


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
        db: _ResourceStore,
        config: HarvestConfig,
        ocr: Callable[..., str] = ocr_tooltip,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random = _DEFAULT_RNG,
        logger: Logger | None = None,
        grid: DofusGridMapper | None = None,
        combat_detect: Callable[[Image.Image], bool] = detect_combat,
        combat_wait: Callable[[], None] | None = None,
    ) -> None:
        self._client = client
        self._capture = capture
        self._db = db
        self._config = config
        self._ocr = ocr
        self._sleep = sleep
        self._rng = rng
        self._logger = logger
        self._grid = grid
        self._combat_detect = combat_detect
        self._combat_wait = combat_wait
        #: cell_id -> "collected" | "skipped" for the current sweep (inspectable).
        self._memory: dict[int, str] = {}
        # cell_id -> [(map_id, gfx_id), ...]; a cell can hold several interactives.
        self._cells: dict[int, list[tuple[int, int | None]]] = {}
        if grid is not None:
            for cell in db.get_map_resources(config.map_x, config.map_y):
                self._cells.setdefault(cell.cell_id, []).append((cell.map_id, cell.gfx_id))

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

    def _hover(self, halo: Halo) -> tuple[str, Image.Image]:
        """Hover, capture and OCR a halo; return ``(normalized_text, image)``."""
        self._client.hover(halo.x, halo.y)
        self._sleep(self._config.hover_wait)
        image = self._capture()
        text = self._ocr(image, self._config.language, near=(halo.x, halo.y))
        normalized = normalize_name(text)
        self._log(f"halo ({halo.x},{halo.y}) ocr={text!r}")
        if self._config.debug_dir is not None:
            self._save_debug(image, halo)
        return normalized, image

    def _pause_on_combat(self, image: Image.Image) -> bool:
        """Pause and wait for the user when a fight (red/blue cells) is on screen."""
        if not self._combat_detect(image):
            return False
        self._log("Combat detected; pausing")
        if self._combat_wait is not None:
            self._combat_wait()
        else:
            input("Combat detected. Press Enter to resume...")
        return True

    def _inspect(self, halo: Halo, names: set[str]) -> str:
        """Hover a halo and classify it: ``available`` | ``depleted`` | ``other``."""
        normalized, _image = self._hover(halo)
        verdict = classify_tooltip(normalized, names)
        self._log(f"halo ({halo.x},{halo.y}) verdict={verdict}")
        if verdict == "available":
            self._record_discovery(halo, normalized)
        return verdict

    def _record_discovery(self, halo: Halo, normalized_text: str) -> None:
        """Fix the database: associate this halo's cell ``gfx_id`` with the OCR resource.

        Only runs when a grid mapper is supplied. A cell is skipped only when it is
        already runtime-verified (a ``cell_overrides`` entry); otherwise the OCR
        reading replaces the statistical guess one-by-one, verified.
        """
        if self._grid is None:
            return
        cell_id = self._grid.pixel_to_cell(halo.x, halo.y)
        if cell_id is None or cell_id not in self._cells:
            return
        for map_id, gfx_id in self._cells[cell_id]:
            if self._db.cell_resource(map_id, cell_id) is not None:
                continue  # already runtime-verified -> skip
            # Trust the resolved mapping when it is PROBABLE/CONFIRMED; only OCR-resolve
            # weakly associated gfxs, so a noisy reading (e.g. a stray "or") cannot
            # override solid evidence.
            resolved = self._db.mapping_of(gfx_id)
            if resolved is not None and resolved[1] in ("PROBABLE", "CONFIRMED"):
                item_id = resolved[0]
            else:
                item_id = self._db.resolve_item_id(normalized_text)
            if item_id is not None:
                self._db.record_cell_resource(map_id, cell_id, gfx_id, item_id)
                self._log(f"recorded cell {cell_id} gfx={gfx_id} -> item {item_id}")

    def _resource_of(self, map_id: int, cell_id: int, gfx_id: int | None) -> int | None:
        """The resource of one cell: runtime-confirmed, else a PROBABLE/CONFIRMED mapping."""
        return self._db.resolved_resource(map_id, cell_id, gfx_id)

    def _target_cells(self, item_id: int, *, include_weak: bool = False) -> list[int]:
        """Cell ids on the configured map that can hold ``item_id`` (a cell may hold
        several interactives, so scan every gfx of every cell).

        Strict mode (auto sweeps): runtime-confirmed cells and PROBABLE/CONFIRMED
        mappings only — weakly associated graphics are never auto-targeted. With
        ``include_weak`` (explicit ``--resource``), every cell the DB lists for the
        resource at any resolution status is included. Cells are visited in listed
        order, starting from the first.
        """
        cells: set[int] = set()
        for cell_id, entries in self._cells.items():
            for map_id, gfx_id in entries:
                if self._resource_of(map_id, cell_id, gfx_id) == item_id:
                    cells.add(cell_id)
                elif include_weak:
                    resolved = self._db.mapping_of(gfx_id)
                    if resolved is not None and resolved[0] == item_id:
                        cells.add(cell_id)
        return sorted(cells)

    def _cell_item_at(self, halo: Halo) -> int | None:
        """The resource_id of the cell a halo sits on (override first, else gfx)."""
        if self._grid is None:
            return None
        cell_id = self._grid.pixel_to_cell(halo.x, halo.y)
        if cell_id is None or cell_id not in self._cells:
            return None
        for map_id, gfx_id in self._cells[cell_id]:
            item = self._resource_of(map_id, cell_id, gfx_id)
            if item is not None:
                return item
        return None

    def sweep_resource(self, item_id: int, *, include_weak: bool = False) -> dict[str, int]:
        """Sweep every cell that can hold ``item_id`` — one visit per cell, one pass.

        ``include_weak`` (explicit ``--resource``) also visits cells the DB lists for
        the resource at any resolution status, starting from the first cell.

        Session memory decides where the bot goes: a cell visited this session is
        never revisited ("I'm on this cell, harvest is not available / available,
        I will not go on it again"). When the pass is done the resource's area is
        cleaned up; the caller (``run``) moves on to the next resource of the map.
        """
        if self._grid is None:
            raise ValueError("sweep_resource requires a grid mapper")
        target = self._target_cells(item_id, include_weak=include_weak)
        names = self._load_names()
        available = harvested = 0
        for cell_id in target:
            if cell_id in self._memory:
                self._log(
                    f"cell {cell_id}: already visited this session ({self._memory[cell_id]}) "
                    "-> will not go on it again"
                )
                continue
            # Pause on a fight before hovering; re-check the same cell after resume.
            while True:
                frame = self._capture()
                self._save_frame(frame, f"cell_{cell_id}")
                if not self._pause_on_combat(frame):
                    break
            x, y = self._grid.cell_to_pixel(cell_id)
            halo = Halo(int(x), int(y), 1)
            normalized, _image = self._hover(halo)
            # classify_tooltip is the harvest signal: available only on a resource
            # name or "Faucher" match; depleted, garbled (no tooltip rendered) or
            # empty -> skip, never click.
            verdict = classify_tooltip(normalized, names)
            if verdict != "available":
                self._memory[cell_id] = "skipped"
                self._log(f"cell {cell_id}: harvest not available -> will not go on it again")
                continue
            self._record_discovery(halo, normalized)
            available += 1
            self._log(f"cell {cell_id}: harvest available -> clicking, will not go on it again")
            self._client.click(int(x), int(y))
            harvested += 1
            self._memory[cell_id] = "collected"
            self._sleep(self._rng.randint(*self._config.timeout))
        self._log(f"Sweep resource {item_id}: {harvested}/{available} harvested over {len(target)} cells")
        return {"available": available, "harvested": harvested}

    def _save_frame(self, image: Image.Image, label: str) -> None:
        """Save the full captured window frame to ``debug_dir`` (debug calibration)."""
        if self._config.debug_dir is None:
            return
        directory = Path(self._config.debug_dir)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"frame_{label}.png"
        image.save(path)
        self._log(f"saved frame {path}")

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
        """Scan for the first available resource, clean up its whole area, then move
        on to the next resources of the map until it is cleaned up too.

        Returns ``{"available": <n>, "harvested": <n>, "rounds": <n>}``.
        """
        names = self._load_names()
        self._log(f"Harvest map ({self._config.map_x},{self._config.map_y}): {len(names)} resource names")
        harvested = available = 0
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
                self._save_frame(image, f"round_{rounds}")
                if self._pause_on_combat(image):
                    continue
                halos = detect_halos(image, self._config.halo_threshold, self._config.halo_min_size)
                harvested_one = False
                for halo in halos:
                    # A cell already visited this session is never revisited.
                    if self._grid is not None:
                        cell_id = self._grid.pixel_to_cell(halo.x, halo.y)
                        if cell_id is not None and cell_id in self._memory:
                            self._log(
                                f"cell {cell_id}: already visited this session ({self._memory[cell_id]}) "
                                "-> will not go on it again"
                            )
                            continue
                    verdict = self._inspect(halo, names)
                    if verdict == "available":
                        item_id = self._cell_item_at(halo)
                        if item_id is not None:
                            # First resource encountered: clean up its whole area,
                            # then move on to the next resources of the map.
                            self._log(f"First resource detected: item {item_id}; sweeping its cells")
                            result = self.sweep_resource(item_id)
                            available += result["available"]
                            harvested += result["harvested"]
                            for other_id in self._map_resource_ids():
                                if other_id == item_id:
                                    continue
                                self._log(f"Area cleaned up; moving to the next resource: item {other_id}")
                                result = self.sweep_resource(other_id)
                                available += result["available"]
                                harvested += result["harvested"]
                            self._log("Map cleaned up; move on to the next map")
                            return {"available": available, "harvested": harvested, "rounds": rounds}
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
        return {"available": available, "harvested": harvested, "rounds": rounds}

    def _map_resource_ids(self) -> list[int]:
        """Every resource the DB lists on this map, sorted (deterministic order)."""
        return sorted(
            {s.item_id for s in self._db.get_resource_summary(self._config.map_x, self._config.map_y)}
        )


class _HarvestClient(Protocol):
    """Structural type: the client actions the harvest loop needs."""

    def key_down(self, key: str) -> None: ...

    def key_up(self, key: str) -> None: ...

    def hover(self, x: int, y: int) -> tuple[int, int]: ...

    def click(self, x: int, y: int) -> tuple[int, int]: ...
