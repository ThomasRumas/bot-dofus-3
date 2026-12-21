"""One-map harvest loop: grid-sweep every resource the database lists.

The grid mapper turns cell ids into window pixels, so harvest targets come from
the database, not from screen scanning: no Y press, no halo detection. For each
resource on the map, every cell that can hold it is hovered, the tooltip is OCR'd,
and the cell is clicked when the resource name matches the map's harvest list or
the "Faucher" button is present, and the node is not depleted ("Epuisé").
Clicking makes the player walk over and harvest automatically — no adjacency or
navigation needed. A configurable timeout separates harvests and a combat pause
interrupts the sweep.

The database is read (the map's harvest names) and **written**: when a grid mapper is
supplied, each available cell whose resource is still unknown is OCR'd, resolved
to an item and recorded into ``cell_overrides``, fixing the map as the bot works.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from bot_dofus_3.application.ports import HarvestClient, LoggerLike, ResourceStore
from bot_dofus_3.domain.grid import DofusGridMapper
from bot_dofus_3.domain.tooltip import classify_tooltip, normalize_name

__all__ = ["HarvestConfig", "HarvestRunner"]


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
    #: Pause after hovering, before re-capturing, so the tooltip can appear.
    hover_wait: float = 0.4
    #: Safety stop after this many scan rounds (None = until nothing harvestable).
    max_rounds: int | None = None
    #: When set, every hovered tooltip crop is saved here (PNG) for debugging.
    debug_dir: str | None = None
    #: When set, only these resources are swept (intersection with the map's,
    #: sorted map order preserved); None sweeps every resource the DB lists.
    item_ids: list[int] | None = None


#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


class HarvestRunner:
    """Drive one-map harvesting. Every side effect is injectable for tests."""

    def __init__(
        self,
        *,
        client: HarvestClient,
        capture: Callable[[], Image.Image],
        db: ResourceStore,
        config: HarvestConfig,
        ocr: Callable[..., str],
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random = _DEFAULT_RNG,
        logger: LoggerLike | None = None,
        grid: DofusGridMapper | None = None,
        # None (default) disables detection: the detector false-positived and wedged the
        # stop loop (user 2026-12-21); the seam stays for the re-wire.
        combat_detect: Callable[[Image.Image], bool] | None = None,
        combat_wait: Callable[[], None] | None = None,
        # Debug-only: crops the hovered tooltip box in _save_debug; None saves the full frame.
        tooltip_box: Callable[..., tuple[int, int, int, int] | None] | None = None,
        # Cooperative stop (the API run controller injects it): checked between cells and
        # between resource rounds; None never stops (the default).
        should_stop: Callable[[], bool] | None = None,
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
        self._tooltip_box = tooltip_box
        self._should_stop = should_stop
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

    def _stop_requested(self) -> bool:
        """Cooperative stop signal (injected by the API run controller); None never stops."""
        return self._should_stop is not None and self._should_stop()

    def _load_names(self) -> set[str]:
        """Normalised harvest resource names present on the configured map."""
        names: set[str] = set()
        for summary in self._db.get_resource_summary(self._config.map_x, self._config.map_y):
            for name in (summary.name_fr, summary.name_en):
                if name:
                    names.add(normalize_name(name))
        return names

    def _hover(self, x: int, y: int) -> tuple[str, Image.Image]:
        """Hover, capture and OCR a point; return ``(normalized_text, image)``."""
        self._client.hover(x, y)
        self._sleep(self._config.hover_wait)
        image = self._capture()
        text = self._ocr(image, self._config.language, near=(x, y))
        normalized = normalize_name(text)
        self._log(f"hover ({x},{y}) ocr={text!r}")
        if self._config.debug_dir is not None:
            self._save_debug(image, x, y)
        return normalized, image

    def _pause_on_combat(self, image: Image.Image) -> bool:
        """Pause and wait for the user when a fight (red/blue cells) is on screen.

        No detector wired (the default) -> never pauses.
        """
        if self._combat_detect is None:
            return False
        if not self._combat_detect(image):
            return False
        self._log("Combat detected; pausing")
        if self._combat_wait is not None:
            self._combat_wait()
        else:
            input("Combat detected. Press Enter to resume...")
        return True

    def _record_discovery(self, x: int, y: int, normalized_text: str) -> None:
        """Fix the database: associate the cell under ``(x, y)`` with the OCR resource.

        Only runs when a grid mapper is supplied. A cell is skipped only when it is
        already runtime-verified (a ``cell_overrides`` entry); otherwise the OCR
        reading replaces the statistical guess one-by-one, verified.
        """
        if self._grid is None:
            return
        cell_id = self._grid.pixel_to_cell(x, y)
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
        ``include_weak=True``, every cell the DB lists for the resource at any
        resolution status is included. Cells are visited in listed order, starting
        from the first.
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

    def sweep_resource(self, item_id: int, *, include_weak: bool = False) -> dict[str, int]:
        """Sweep every cell that can hold ``item_id`` — one visit per cell, one pass.

        ``include_weak=True`` also visits cells the DB lists for the resource at
        any resolution status, starting from the first cell.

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
            if self._stop_requested():
                self._log("Stop requested; ending sweep")
                break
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
            x, y = int(x), int(y)
            normalized, _image = self._hover(x, y)
            # classify_tooltip is the harvest signal: available only on a resource
            # name or "Faucher" match; depleted, garbled (no tooltip rendered) or
            # empty -> skip, never click.
            verdict = classify_tooltip(normalized, names)
            if verdict != "available":
                self._memory[cell_id] = "skipped"
                self._log(f"cell {cell_id}: harvest not available -> will not go on it again")
                continue
            self._record_discovery(x, y, normalized)
            available += 1
            self._log(f"cell {cell_id}: harvest available -> clicking, will not go on it again")
            self._client.click(x, y)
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

    def _save_debug(self, image: Image.Image, x: int, y: int) -> None:
        """Write the hovered tooltip box and the hovered region to ``debug_dir``.

        The region crop is centred on the click point ``(x, y)`` so the
        sprite can be compared against where the bot actually clicks.
        """
        directory = Path(self._config.debug_dir or ".")
        directory.mkdir(parents=True, exist_ok=True)
        box = self._tooltip_box(image, near=(x, y)) if self._tooltip_box is not None else None
        if box is not None:
            x0, y0, x1, y1 = box
            crop = image.crop((max(0, x0 - 4), max(0, y0 - 4), x1 + 5, y1 + 5))
            path = directory / f"point_{x}_{y}_box.png"
        else:
            crop = image
            path = directory / f"point_{x}_{y}_full.png"
        crop.save(path)
        self._log(f"saved debug {path}")

        # Region crop centred on the click point, to inspect sprite vs click spot.
        radius = 90
        width, height = image.size
        region = image.crop(
            (
                max(0, x - radius),
                max(0, y - radius),
                min(width, x + radius),
                min(height, y + radius),
            )
        )
        region_path = directory / f"point_{x}_{y}_region.png"
        region.save(region_path)
        self._log(f"saved debug {region_path}")

    def run(self) -> dict[str, int]:
        """Grid-sweep every resource the database lists on this map, one at a time.

        With ``config.item_ids`` set, only the selected resources present on the
        map are swept (see ``_map_resource_ids``). The grid mapper turns each
        cell id into a window pixel, so targets come from the database, not from
        screen scanning: no Y press, no halo
        detection. ``sweep_resource`` hovers, OCRs and clicks each cell (pausing
        on combat only when a detector is wired), and a cell visited in one sweep
        is never revisited.

        Returns ``{"available": <n>, "harvested": <n>, "rounds": <n>}`` where
        ``rounds`` counts the resources swept.
        """
        names = self._load_names()
        self._log(f"Harvest map ({self._config.map_x},{self._config.map_y}): {len(names)} resource names")
        available = harvested = rounds = 0
        for item_id in self._map_resource_ids():
            if self._stop_requested():
                self._log("Stop requested; ending harvest run")
                break
            if self._config.max_rounds is not None and rounds >= self._config.max_rounds:
                self._log(f"Max rounds reached ({rounds}); stopping")
                break
            rounds += 1
            self._log(f"Sweeping resource: item {item_id}")
            result = self.sweep_resource(item_id)
            available += result["available"]
            harvested += result["harvested"]
        self._log("Map cleaned up; move on to the next map")
        return {"available": available, "harvested": harvested, "rounds": rounds}

    def _map_resource_ids(self) -> list[int]:
        """Every resource the DB lists on this map, sorted (deterministic order).

        With ``config.item_ids`` set, only the intersection with the selection
        is swept: sorted map order is preserved and selected ids absent from
        the map (unknown or negative included) are skipped.
        """
        item_ids = sorted(
            {s.item_id for s in self._db.get_resource_summary(self._config.map_x, self._config.map_y)}
        )
        if self._config.item_ids is not None:
            selected = set(self._config.item_ids)
            item_ids = [item_id for item_id in item_ids if item_id in selected]
        return item_ids
