"""One-map harvest loop: a discovery pass over the map's interactive cells.

The grid mapper turns cell ids into window pixels, so harvest targets come from
the database, not from screen scanning: no Y press, no halo detection. Every
interactive cell the database lists is hovered and its tooltip OCR'd once per
session; a cell is clicked when the reading classifies as available (a resource
name or the "Faucher" button, node not depleted "Epuisé") and the cell's
discovered resource matches the selection. Clicking makes the player walk over
and harvest automatically — no adjacency or navigation needed. A configurable
timeout separates harvests and a combat pause interrupts the pass.

The database is read (the map's harvest names) and **written**: when a grid mapper
is supplied, every scanned cell's reading is recorded into ``cell_overrides`` as
a runtime override — weak mappings are corrected, resources the database never
mapped are learned — fixing the map as the bot works. ``sweep_resource`` stays
the targeted per-resource sweep API.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from bot_dofus_3.application.ports import (
    CapturedFrame,
    HarvestClient,
    LoggerLike,
    ResourceStore,
)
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
    #: Safety stop after this many cells are scanned (None = scan them all).
    max_rounds: int | None = None
    #: When set, every hovered tooltip crop is saved here (PNG) for debugging.
    debug_dir: str | None = None
    #: When set, only cells whose discovered resource is in this selection are
    #: harvested (cells are still scanned and recorded); None harvests every
    #: discovered resource the map holds.
    item_ids: list[int] | None = None
    #: Narrows the map lookup to one world when several worlds share (map_x,
    #: map_y) — path runs carry their step's world here. None (single-map runs,
    #: which carry no world on the wire) queries every world at the coordinate:
    #: a documented limitation at shared coordinates.
    world_map: int | None = None


#: Default RNG shared by runners that do not pass one.
_DEFAULT_RNG: random.Random = random.Random()


class HarvestRunner:
    """Drive one-map harvesting. Every side effect is injectable for tests."""

    def __init__(
        self,
        *,
        client: HarvestClient,
        capture: Callable[[], CapturedFrame],
        db: ResourceStore,
        config: HarvestConfig,
        ocr: Callable[..., str],
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random = _DEFAULT_RNG,
        logger: LoggerLike | None = None,
        grid: DofusGridMapper | None = None,
        # None (default) disables detection: the detector false-positived and wedged the
        # stop loop (user 2026-12-21); the seam stays for the re-wire.
        combat_detect: Callable[[CapturedFrame], bool] | None = None,
        combat_wait: Callable[[], None] | None = None,
        # Debug-only: crops the hovered tooltip box in _save_debug; None saves the full frame.
        tooltip_box: Callable[..., tuple[int, int, int, int] | None] | None = None,
        # Cooperative stop (the API run controller injects it): checked between cells;
        # None never stops (the default).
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
        #: cell_id -> "collected" | "skipped" for this runner's session (inspectable).
        self._memory: dict[int, str] = {}
        # cell_id -> [(map_id, gfx_id), ...]; a cell can hold several interactives.
        self._cells: dict[int, list[tuple[int, int | None]]] = {}
        if grid is not None:
            for cell in db.get_map_resources(
                config.map_x, config.map_y, world_map=config.world_map
            ):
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
        for summary in self._db.get_resource_summary(
            self._config.map_x, self._config.map_y, world_map=self._config.world_map
        ):
            for name in (summary.name_fr, summary.name_en):
                if name:
                    names.add(normalize_name(name))
        return names

    def _hover(self, x: int, y: int) -> tuple[str, CapturedFrame]:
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

    def _pause_on_combat(self, image: CapturedFrame) -> bool:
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

    def _resolved_items(self, cell_id: int) -> list[int]:
        """The resources the cell resolves to across its interactive entries.

        The discovery just recorded its readings, so runtime overrides and
        PROBABLE/CONFIRMED mappings both surface here. Matching the selection
        against ANY entry is the policy (:meth:`_target_cells` uses the same
        any-entry rule).
        """
        items: list[int] = []
        for map_id, gfx_id in self._cells.get(cell_id, []):
            item = self._db.resolved_resource(map_id, cell_id, gfx_id)
            if item is not None:
                items.append(item)
        return items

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
        cleaned up. This targeted sweep is no longer ``run``'s engine: ``run``
        discovers and harvests every interactive cell in one pass (see
        :meth:`run`); this method stays the per-resource sweep API.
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

    def _save_frame(self, image: CapturedFrame, label: str) -> None:
        """Save the full captured window frame to ``debug_dir`` (debug calibration)."""
        if self._config.debug_dir is None:
            return
        directory = Path(self._config.debug_dir)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"frame_{label}.png"
        image.save(path)
        self._log(f"saved frame {path}")

    def _save_debug(self, image: CapturedFrame, x: int, y: int) -> None:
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
        """Discover-and-harvest pass over the map's interactive cells.

        Every interactive cell the database lists (not the full grid) is hovered
        and OCR'd once per session: the reading is recorded to the database as
        a runtime override (:meth:`_record_discovery`), which self-corrects weak
        mappings and learns resources the database never mapped. Cells whose
        discovered resource matches ``config.item_ids`` (every discovered
        resource when the selection is null) are harvested in the same pass,
        gated on the "available" classification. ``sweep_resource`` remains the
        targeted per-resource sweep; this pass no longer routes through it.

        Returns ``{"available": <n>, "harvested": <n>, "rounds": <n>}`` where
        ``rounds`` counts the interactive cells scanned (``max_rounds`` caps
        them) and ``available`` keeps its invariant: cells available AND
        harvested, i.e. ``available == harvested``.
        """
        names = self._load_names()
        self._log(f"Harvest map ({self._config.map_x},{self._config.map_y}): {len(names)} resource names")
        grid = self._grid
        if grid is None:
            # __init__ only loads cells when a grid mapper is wired: nothing to scan.
            return {"available": 0, "harvested": 0, "rounds": 0}
        available = harvested = rounds = 0
        for cell_id in sorted(self._cells):
            if self._stop_requested():
                self._log("Stop requested; ending harvest run")
                break
            if self._config.max_rounds is not None and rounds >= self._config.max_rounds:
                self._log(f"Max rounds reached ({rounds}); stopping")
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
            rounds += 1
            x, y = grid.cell_to_pixel(cell_id)
            x, y = int(x), int(y)
            normalized, _image = self._hover(x, y)
            # classify_tooltip is the harvest signal: available only on a resource
            # name or "Faucher" match; depleted, garbled (no tooltip rendered) or
            # empty -> never click.
            verdict = classify_tooltip(normalized, names)
            # Record the discovery whatever the verdict: a depleted or unclassified
            # tooltip still tells the database what the cell holds.
            self._record_discovery(x, y, normalized)
            items = self._resolved_items(cell_id)
            selected = self._config.item_ids is None or any(
                item in self._config.item_ids for item in items
            )
            if verdict == "available" and items and selected:
                self._log(f"cell {cell_id}: harvest available -> clicking, will not go on it again")
                self._client.click(x, y)
                available += 1
                harvested += 1
                self._memory[cell_id] = "collected"
                self._sleep(self._rng.randint(*self._config.timeout))
            else:
                self._memory[cell_id] = "skipped"
                self._log(f"cell {cell_id}: not harvested (verdict={verdict}) -> will not go on it again")
        self._log("Map cleaned up; move on to the next map")
        return {"available": available, "harvested": harvested, "rounds": rounds}
