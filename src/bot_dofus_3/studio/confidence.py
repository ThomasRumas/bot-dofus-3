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

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

WEIGHTS = {1: 4, 2: 3, 3: 3, 4: 2, 5: 1}
#: monotonic transform: confidence = score / (score + 5), capped at 1
_CONF_DENOM = 5.0


def _tier_counts(conn: sqlite3.Connection, gfx: int, item: int) -> dict[int, int]:
    """Per-tier evidence counts for one (gfx, item) pair."""
    t = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    runtime_maps = conn.execute(
        "SELECT COUNT(DISTINCT map_id) FROM gfx_observations "
        "WHERE gfx_id=? AND item_id=? AND source='runtime'",
        (gfx, item),
    ).fetchone()[0]
    t[1] = conn.execute(
        "SELECT COUNT(*) FROM gfx_observations WHERE gfx_id=? AND item_id=? AND source='runtime'",
        (gfx, item),
    ).fetchone()[0]
    if runtime_maps >= 2:  # bot associated this gfx on more than one map
        t[2] = 1
    t[3] = conn.execute(
        "SELECT COUNT(*) FROM gfx_observations WHERE gfx_id=? AND item_id=? AND source='hand'",
        (gfx, item),
    ).fetchone()[0]
    t[4] = conn.execute(
        "SELECT COUNT(*) FROM gfx_observations WHERE gfx_id=? AND item_id=? "
        "AND source='dofus_maps' AND exact=1",
        (gfx, item),
    ).fetchone()[0]
    t[5] = conn.execute(
        "SELECT COUNT(*) FROM gfx_observations WHERE gfx_id=? AND item_id=? "
        "AND source='dofus_maps' AND method='hungarian_counts'",
        (gfx, item),
    ).fetchone()[0]
    return t


def _manual(conn: sqlite3.Connection, gfx: int) -> list[tuple[int, str]]:
    try:
        rows = conn.execute(
            "SELECT item_id, decision FROM gfx_manual_associations WHERE gfx_id=?", (gfx,)
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [(int(r[0]), str(r[1])) for r in rows]


def score_gfx(conn: sqlite3.Connection, gfx: int) -> tuple[int | None, str, float]:
    """Best (item, status, confidence) for one gfx, applying manual decisions."""
    pairs = [r[0] for r in conn.execute(
        "SELECT DISTINCT item_id FROM gfx_observations WHERE gfx_id=?", (gfx,)
    )]
    rejected = {i for i, d in _manual(conn, gfx) if d == "REJECTED"}
    ambiguous = any(d == "AMBIGUOUS" for _, d in _manual(conn, gfx))

    best: tuple[int, int, float] | None = None  # (item, score, confidence)
    validated = {i for i, d in _manual(conn, gfx) if d == "VALIDATED"}
    for item in pairs:
        if item in rejected:
            continue
        t = _tier_counts(conn, gfx, item)
        t[3] += 1 if item in validated else 0  # human validation counts as T3
        score = sum(WEIGHTS[k] * v for k, v in t.items())
        conf = min(1.0, score / (score + _CONF_DENOM))
        if best is None or score > best[1]:
            best = (item, score, conf)

    if best is None:
        return None, "UNKNOWN", 0.0
    item, score, conf = best
    t = _tier_counts(conn, gfx, item)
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
    with sqlite3.connect(db_path) as conn:
        gfxs = [r[0] for r in conn.execute("SELECT DISTINCT gfx_id FROM gfx_observations")]
        now = datetime.now(UTC).isoformat()
        rows = []
        for gfx in gfxs:
            item, status, conf = score_gfx(conn, gfx)
            rows.append((gfx, item, status, conf, now, "auto"))
        conn.execute("DELETE FROM gfx_resource_mapping")
        conn.executemany(
            "INSERT INTO gfx_resource_mapping (gfx_id, item_id, status, confidence, updated_at, source) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        return len(rows)
