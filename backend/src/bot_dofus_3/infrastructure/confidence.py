"""Single source of truth for gfx -> resource confidence.

Replaces the ad-hoc scoring in ``gfx_resolution.resolve``. Evidence is ranked in the
approved descending order and combined with fixed weights:

    T1 bot confirmation by cells   (runtime cell_overrides, OCR)   weight 4
    T2 bot global gfx association  (runtime on >=2 distinct maps)  weight 3
    T3 human validation            (manual VALIDATED + hand labels) weight 3
    T4 Dofus Maps validation       (exact per-coordinate)          weight 2
    T5 Hungarian validation        (count-match inference)         weight 1

``score`` is the weighted evidence sum; ``confidence`` is a monotonic 0..1 transform of
it; ``status`` follows the highest tier present. Manual REJECTED removes an item and
manual AMBIGUOUS forces the AMBIGUOUS status. Writes ``gfx_resource_mapping`` so the bot
and the studio read the same table.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from bot_dofus_3.infrastructure.db import session_scope
from bot_dofus_3.infrastructure.repositories import (
    ManualRepository,
    MappingRepository,
    ObservationRepository,
)

WEIGHTS = {1: 4, 2: 3, 3: 3, 4: 2, 5: 1}
#: monotonic transform: confidence = score / (score + 5), capped at 1
_CONF_DENOM = 5.0


def _tiers(observations: ObservationRepository, gfx: int, item: int) -> dict[int, int]:
    """Per-tier evidence counts for one (gfx, item) pair."""
    runtime_obs, runtime_maps, hand_obs, dofus_exact, hungarian = observations.tier_counts(
        gfx, item
    )
    return {
        1: runtime_obs,
        2: int(runtime_maps >= 2),  # bot associated this gfx on more than one map
        3: hand_obs,
        4: dofus_exact,
        5: hungarian,
    }


def score_gfx(session: Session, gfx: int) -> tuple[int | None, str, float]:
    """Best (item, status, confidence) for one gfx, applying manual decisions."""
    observations = ObservationRepository(session)
    manual = ManualRepository(session)
    decisions = manual.associations_for(gfx)
    rejected = {item for item, decision, _ in decisions if decision == "REJECTED"}
    ambiguous = any(decision == "AMBIGUOUS" for _, decision, _ in decisions)
    validated = {item for item, decision, _ in decisions if decision == "VALIDATED"}

    best: tuple[int, int, float] | None = None  # (item, score, confidence)
    for item in observations.observed_items(gfx):
        if item in rejected:
            continue
        t = _tiers(observations, gfx, item)
        t[3] += 1 if item in validated else 0  # human validation counts as T3
        score = sum(WEIGHTS[k] * v for k, v in t.items())
        conf = min(1.0, score / (score + _CONF_DENOM))
        if best is None or score > best[1]:
            best = (item, score, conf)

    if best is None:
        return None, "UNKNOWN", 0.0
    item, score, conf = best
    t = _tiers(observations, gfx, item)
    if ambiguous:
        status = "AMBIGUOUS"
    elif t[1] or t[3]:
        status = "CONFIRMED"
    elif t[2] or t[4]:
        status = "PROBABLE"
    else:
        status = "CANDIDATE"
    return item, status, conf


def score_all(db_path: str | Path) -> int:
    """Score every gfx and write ``gfx_resource_mapping``. Returns the number of rows."""
    now = datetime.now(UTC).isoformat()
    rows: list[tuple[int, int | None, str, float, str, str]] = []
    with session_scope(db_path) as session:
        observations = ObservationRepository(session)
        for gfx in observations.observed_gfxs():
            item, status, conf = score_gfx(session, gfx)
            rows.append((gfx, item, status, conf, now, "auto"))
        MappingRepository(session).replace_mapping(rows)
    return len(rows)
