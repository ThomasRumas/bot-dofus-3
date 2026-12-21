"""Feature 007: the SQLAlchemy repositories + the schema/migration seams.

Covers the bot-owned table models (fresh-DB schema, the legacy ``source`` ALTER
path, AUTOINCREMENT history), every repository's read/write semantics, the
tolerant reads for optional tables (all of them, since 012), and one golden
pipeline run pinning the exact rows the raw-SQL implementation used to write.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from bot_dofus_3.infrastructure.db import session_scope
from bot_dofus_3.infrastructure.gfx_resolution import (
    aggregate_candidates,
    build_observations,
    ensure_manual_schema,
    ensure_schema,
    resolve,
)
from bot_dofus_3.infrastructure.repositories import (
    CandidateRepository,
    CellOverrideRepository,
    ManualRepository,
    MappingRepository,
    ObservationRepository,
)
from bot_dofus_3.infrastructure.studio_store import SqliteStudioStore


def _bot_db(tmp_path: Path) -> Path:
    """A fresh database with every eagerly-created bot table in place."""
    path = tmp_path / "db.sqlite"
    ensure_schema(path)
    ensure_manual_schema(path)
    return path


# --------------------------------------------------------------------------- schema


def test_ensure_schema_creates_bot_tables_on_fresh_db(tmp_path: Path) -> None:
    # AC-1: same tables, columns, types, nullability, defaults and PK order as the old DDL.
    path = tmp_path / "db.sqlite"
    ensure_schema(path)
    ensure_manual_schema(path)
    with sqlite3.connect(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "gfx_observations",
            "gfx_resource_candidates",
            "gfx_resource_mapping",
            "gfx_mapping_conflicts",
            "gfx_manual_associations",
            "gfx_mapping_history",
        } <= tables
        # the two lazily-created tables keep their lazy CREATE IF NOT EXISTS timing
        assert "gfx_overrides" not in tables
        assert "cell_overrides" not in tables

        obs_cols = conn.execute("PRAGMA table_info(gfx_observations)").fetchall()
        assert [(c[1], c[2]) for c in obs_cols] == [
            ("source", "TEXT"),
            ("coord", "TEXT"),
            ("map_id", "INTEGER"),
            ("cell_id", "INTEGER"),
            ("gfx_id", "INTEGER"),
            ("item_id", "INTEGER"),
            ("method", "TEXT"),
            ("exact", "INTEGER"),
            ("sub_area_id", "INTEGER"),
        ]
        assert all(c[3] for c in obs_cols)  # NOT NULL everywhere, as the old DDL
        # PK order of the old DDL: (source, coord, cell_id, gfx_id, item_id) — no map_id
        assert [c[5] for c in obs_cols] == [1, 2, 0, 3, 4, 5, 0, 0, 0]

        map_cols = {c[1]: c for c in conn.execute("PRAGMA table_info(gfx_resource_mapping)")}
        assert map_cols["source"][4] == "'auto'"  # DEFAULT 'auto'
        assert map_cols["source"][3]  # NOT NULL
        assert map_cols["item_id"][3] == 0  # item_id stays nullable

        cand_cols = {c[1]: c for c in conn.execute("PRAGMA table_info(gfx_resource_candidates)")}
        assert cand_cols["share"][2] == "REAL"
        assert [cand_cols[c][5] for c in ("gfx_id", "item_id")] == [1, 2]

        assoc_cols = {c[1]: c for c in conn.execute("PRAGMA table_info(gfx_manual_associations)")}
        assert assoc_cols["confidence"][4] == "1.0"
        assert assoc_cols["notes"][4] == "''"

        hist_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'gfx_mapping_history'"
        ).fetchone()[0]
        assert "AUTOINCREMENT" in hist_sql


def test_ensure_schema_is_idempotent_and_keeps_data(tmp_path: Path) -> None:
    # AC-1 + EC-7: re-running over existing data is a no-op.
    path = _bot_db(tmp_path)
    with session_scope(path) as session:
        ObservationRepository(session).replace_all(
            [("runtime", "1:5:5", 10, 1, 100, 500, "runtime_ocr", 1, 1)]
        )
    ensure_schema(path)
    ensure_manual_schema(path)
    with session_scope(path) as session:
        assert ObservationRepository(session).count() == 1


def test_ensure_schema_adds_source_to_legacy_mapping(tmp_path: Path) -> None:
    # AC-2: the pre-manual-layer database gets the column in place, rows survive.
    path = tmp_path / "db.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE gfx_resource_mapping (
                gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL,
                confidence REAL NOT NULL, updated_at TEXT NOT NULL);
            INSERT INTO gfx_resource_mapping VALUES (100, 500, 'PROBABLE', 0.9, 'old');
            """
        )
    ensure_schema(path)
    with sqlite3.connect(path) as conn:
        cols = {c[1]: c for c in conn.execute("PRAGMA table_info(gfx_resource_mapping)")}
        assert "source" in cols
        assert cols["source"][4] == "'auto'"
        row = conn.execute(
            "SELECT gfx_id, item_id, status, confidence, updated_at, source "
            "FROM gfx_resource_mapping"
        ).fetchone()
        assert row == (100, 500, "PROBABLE", 0.9, "old", "auto")
    ensure_schema(path)  # idempotent: the second run must not error


def test_history_ids_are_not_reused_after_delete(tmp_path: Path) -> None:
    # EC-8: AUTOINCREMENT survived the ORM migration.
    path = _bot_db(tmp_path)
    with session_scope(path) as session:
        manual = ManualRepository(session)
        manual.add_history(1, 10, "validate", None, "CONFIRMED", "", "t")
        manual.add_history(1, 11, "validate", None, "CONFIRMED", "", "t")
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM gfx_mapping_history")
    with session_scope(path) as session:
        ManualRepository(session).add_history(1, 12, "validate", None, "CONFIRMED", "", "t")
    with sqlite3.connect(path) as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM gfx_mapping_history")]
    assert ids == [3]


# --------------------------------------------------------------------------- repositories


def test_observation_repository_roundtrip(tmp_path: Path) -> None:
    path = _bot_db(tmp_path)
    rows = [
        ("runtime", "1:5:5", 10, 1, 100, 500, "runtime_ocr", 1, 1),
        ("runtime", "1:6:6", 11, 1, 100, 500, "runtime_ocr", 1, 1),
        ("hand", "*", -1, -1, 200, 600, "hand_label", 1, -1),
        ("dofus_maps", "1:7:7", -1, -1, 100, 700, "hungarian_counts", 0, -1),
    ]
    with session_scope(path) as session:
        ObservationRepository(session).replace_all(rows)
    with session_scope(path) as session:
        repo = ObservationRepository(session)
        assert repo.count() == 4
        assert sorted(repo.observed_items(100)) == [500, 700]
        assert repo.totals_by_gfx() == {100: 3, 200: 1}
        assert repo.tier_counts(100, 500) == (2, 2, 0, 0, 0)  # 2 runtime obs on 2 maps
        assert repo.tier_counts(100, 700) == (0, 0, 0, 0, 1)  # hungarian inference only
        assert sorted(repo.observed_gfxs()) == [100, 200]
    # replace_all swaps the whole snapshot, it does not append
    with session_scope(path) as session:
        ObservationRepository(session).replace_all(rows[:1])
    with session_scope(path) as session:
        assert ObservationRepository(session).count() == 1


def test_candidate_repository_roundtrip(tmp_path: Path) -> None:
    path = _bot_db(tmp_path)
    rows = [
        (100, 500, 10, 5, 0, 0, 0.6),
        (100, 473, 4, 2, 0, 0, 0.4),
        (660, 400, 8, 4, 0, 2, 1.0),
    ]
    with session_scope(path) as session:
        CandidateRepository(session).replace_all(rows)
    with session_scope(path) as session:
        repo = CandidateRepository(session)
        assert repo.all_rows() == rows
        # score = 3 * verified_count + maps, then obs_count, then item_id (old SQL order)
        assert [item for item, _ in repo.ranked_for(100)] == [500, 473]
        assert [item for item, _ in repo.ranked_for(660)] == [400]


def test_mapping_repository_roundtrip(tmp_path: Path) -> None:
    path = _bot_db(tmp_path)
    mapping_rows = [
        (100, 500, "CONFIRMED", 1.0, "t", "auto"),
        (200, None, "UNKNOWN", 0.0, "t", "auto"),
        (300, 600, "PROBABLE", 0.7, "t", "manual"),
    ]
    with session_scope(path) as session:
        MappingRepository(session).replace_mapping(mapping_rows)
    with session_scope(path) as session:
        repo = MappingRepository(session)
        assert repo.status_of(100) == (500, "CONFIRMED", 1.0)
        assert repo.status_of(200) is None  # NULL item_id reads as unmapped
        assert repo.status_of(999) is None
        assert repo.full_row(300) == {
            "item_id": 600,
            "status": "PROBABLE",
            "confidence": 0.7,
            "source": "manual",
        }
        assert repo.full_row(999) is None
        assert repo.mapped_pairs() == [(100, 500, "CONFIRMED", 1.0), (300, 600, "PROBABLE", 0.7)]
        assert repo.rows_for_gfxs([100, 300]) == {100: (500, "CONFIRMED"), 300: (600, "PROBABLE")}
        assert repo.rows_for_gfxs([]) == {}
    # conflicts: duplicate primary keys are ignored (INSERT OR IGNORE)
    with session_scope(path) as session:
        MappingRepository(session).replace_conflicts(
            [
                (-1, 100, 500, "disagrees_mapping"),
                (-1, 100, 500, "disagrees_mapping"),
                (-1, 100, 473, "x"),
            ]
        )
    with session_scope(path) as session:
        repo = MappingRepository(session)
        assert repo.conflict_count() == 2
        assert repo.superseded_items(100, "x") == [473]


def test_manual_upsert_semantics(tmp_path: Path) -> None:
    # EC-4: validate refreshes confidence on conflict; reject/ambiguous keep it.
    path = _bot_db(tmp_path)
    with session_scope(path) as session:
        manual = ManualRepository(session)
        manual.upsert_association(100, 500, "VALIDATED", "n1", "t1", confidence=0.7, touch_confidence=True)
        manual.upsert_association(100, 500, "VALIDATED", "n2", "t2", confidence=0.9, touch_confidence=True)
        manual.upsert_association(100, 500, "REJECTED", "n3", "t3")
        assert manual.associations_for(100) == [(500, "REJECTED", 0.9)]
        manual.add_history(100, 500, "reject", {"item_id": 500, "status": "CONFIRMED"}, "UNKNOWN", "n3", "t3")
    with session_scope(path) as session:
        manual = ManualRepository(session)
        assert manual.count_for_gfx(100) == 1
        manual.delete_association(100, 500)
        assert manual.count_for_gfx(100) == 0
        manual.delete_association(100, None)  # delete-all path: fine when nothing is left
    with sqlite3.connect(path) as conn:
        hist = conn.execute(
            "SELECT gfx_id, item_id, event, old_item_id, old_status, new_status, "
            "source, notes, created_at FROM gfx_mapping_history"
        ).fetchall()
    assert hist == [(100, 500, "reject", 500, "CONFIRMED", "UNKNOWN", "admin", "n3", "t3")]


def test_hand_label_and_cell_override_upserts(tmp_path: Path) -> None:
    path = _bot_db(tmp_path)
    with session_scope(path) as session:
        manual = ManualRepository(session)
        manual.upsert_hand_labels([(1, 100), (1, 200)])  # same gfx twice: last wins
        manual.upsert_hand_labels([(2, 300)])
        assert manual.hand_labels() == [(1, 200), (2, 300)]
        assert manual.hand_label_for(1) == 200
        assert manual.hand_label_for(9) is None
        manual.delete_hand_label(1)
        assert manual.hand_label_for(1) is None
    with session_scope(path) as session:
        cells = CellOverrideRepository(session)
        cells.upsert(10, 0, 650, 473, "runtime")
        cells.upsert(10, 0, 999, 303, "hand")  # re-record: item+source change, gfx stays
        assert cells.get(10, 0) == 303
        assert cells.get(10, 1) is None
        assert cells.rows_for_map(10) == [(0, 303)]
        assert cells.all_rows() == [(10, 0, 650, 303, "hand")]


def test_optional_tables_read_empty(tmp_path: Path) -> None:
    # EC-1: the tolerant reads answer like the old sqlite3.OperationalError fallbacks.
    path = tmp_path / "raw.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE maps (map_id INTEGER PRIMARY KEY)")
    with session_scope(path) as session:
        assert ManualRepository(session).associations_for(1) == []
        assert ManualRepository(session).all_associations() == []
        assert ManualRepository(session).hand_labels() == []
        assert ManualRepository(session).hand_label_for(1) is None
        assert MappingRepository(session).status_of(1) is None
        assert MappingRepository(session).full_row(1) is None
        assert CellOverrideRepository(session).get(1, 1) is None
        assert CellOverrideRepository(session).all_rows() == []
        assert CandidateRepository(session).ranked_for(1) == []


def test_review_cell_read_tolerates_a_missing_table(tmp_path: Path) -> None:
    # 012 supersedes 007's EC-2 for this read path: the real DB has no cell_overrides
    # until the first write, so a missing table reads as "no overrides" — [] — exactly
    # like the tolerant get()/all_rows() above, instead of raising.
    path = tmp_path / "raw.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE maps (map_id INTEGER PRIMARY KEY)")
    with session_scope(path) as session:
        assert CellOverrideRepository(session).rows_for_map(1) == []


def test_mapping_reads_work_on_a_legacy_partial_table(tmp_path: Path) -> None:
    # EC-3: a pre-``source`` mapping table still answers the 3-column read; the
    # 4-column studio read degrades to None exactly like the old code did.
    path = tmp_path / "db.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE gfx_resource_mapping (gfx_id INTEGER, item_id INTEGER, status TEXT, confidence REAL);
            INSERT INTO gfx_resource_mapping VALUES (650, 303, 'CONFIRMED', 1.0);
            """
        )
    with session_scope(path) as session:
        repo = MappingRepository(session)
        assert repo.status_of(650) == (303, "CONFIRMED", 1.0)
        assert repo.full_row(650) is None


def test_session_scope_rolls_back_on_error(tmp_path: Path) -> None:
    # EC-5: one transaction per scope, commit on exit / rollback on error.
    path = _bot_db(tmp_path)
    with pytest.raises(RuntimeError, match="boom"), session_scope(path) as session:
        ObservationRepository(session).replace_all(
            [("runtime", "1:5:5", 10, 1, 100, 500, "runtime_ocr", 1, 1)]
        )
        raise RuntimeError("boom")
    with session_scope(path) as session:
        assert ObservationRepository(session).count() == 0


def test_bulk_inserts_survive_the_sqlite_bind_parameter_limit(tmp_path: Path) -> None:
    # Regression found on the real data DB: one multi-row INSERT ... VALUES
    # exceeded SQLITE_MAX_VARIABLE_NUMBER (32766 on sqlite 3.53) — the pipeline
    # writes ~4900 observations x 9 columns. Bulk inserts must bind one row at
    # a time, like the old raw-SQL executemany.
    path = _bot_db(tmp_path)
    rows = [("runtime", f"1:{i}:{i}", 1, i, 100, 500, "runtime_ocr", 1, 1) for i in range(4000)]
    with session_scope(path) as session:
        ObservationRepository(session).replace_all(rows)
    with session_scope(path) as session:
        repo = ObservationRepository(session)
        assert repo.count() == 4000
        assert repo.totals_by_gfx() == {100: 4000}

    # the hand-label upsert path binds the same way (2 columns -> 17000 pairs)
    with session_scope(path) as session:
        ManualRepository(session).upsert_hand_labels([(i, i) for i in range(17000)])
    with session_scope(path) as session:
        assert len(ManualRepository(session).hand_labels()) == 17000


# --------------------------------------------------------------------------- store seam


def test_bulk_validate_and_remove_via_the_store(tmp_path: Path) -> None:
    """The studio's batch writes keep their bookkeeping through the repositories."""
    db = tmp_path / "db.sqlite"
    ensure_schema(db)
    ensure_manual_schema(db)
    with sqlite3.connect(db) as conn:
        # the rebuild pipeline reads the client tables (as it always did)
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resource_subarea_counts (item_id INTEGER, sub_area_id INTEGER, count INTEGER);
            """
        )
    store = SqliteStudioStore(db_path=db)
    assert store.bulk_validate([(100, 500), (101, 600)], notes="bulk")["validated"] == 2
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT gfx_id, item_id, decision FROM gfx_manual_associations ORDER BY gfx_id"
        ).fetchall() == [(100, 500, "VALIDATED"), (101, 600, "VALIDATED")]
        assert conn.execute("SELECT COUNT(*) FROM gfx_mapping_history").fetchone()[0] == 2
        assert conn.execute(
            "SELECT gfx_id, item_id FROM gfx_overrides ORDER BY gfx_id"
        ).fetchall() == [(100, 500), (101, 600)]
        old = conn.execute(
            "SELECT item_id, status FROM gfx_resource_mapping WHERE gfx_id = 100"
        ).fetchone()
    assert old == (500, "CONFIRMED")  # the rebuild reflected the batch decision

    out = store.remove_association(100, None)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM gfx_manual_associations").fetchone()[0] == 1
        # no manual decision left -> the stale hand label is dropped
        assert conn.execute(
            "SELECT COUNT(*) FROM gfx_overrides WHERE gfx_id = 100"
        ).fetchone()[0] == 0
    old = out["old"]
    assert isinstance(old, dict) and old["item_id"] == 500
    assert out["new"] is None  # nothing resolves gfx 100 after the removal + rebuild


# --------------------------------------------------------------------------- golden pipeline


def test_pipeline_writes_same_rows_as_raw_sql(tmp_path: Path) -> None:
    # AC-3: one full pipeline run pins the exact rows the raw-SQL version wrote.
    path = tmp_path / "db.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            CREATE TABLE resource_subarea_counts (item_id INTEGER, sub_area_id INTEGER, count INTEGER);
            CREATE TABLE cell_overrides (map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT, PRIMARY KEY (map_id, cell_id));
            """
        )
        conn.execute("INSERT INTO maps VALUES (10, 1, 5, 5, 1)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 1, 1, 100)")
        conn.execute("INSERT INTO cell_overrides VALUES (10, 1, 100, 500, 'runtime')")

    build_observations(path)
    aggregate_candidates(path)
    resolve(path)

    with sqlite3.connect(path) as conn:
        obs = conn.execute(
            "SELECT source, coord, map_id, cell_id, gfx_id, item_id, method, exact, sub_area_id "
            "FROM gfx_observations"
        ).fetchall()
        assert obs == [("runtime", "1:5:5", 10, 1, 100, 500, "runtime_ocr", 1, 1)]
        cands = conn.execute(
            "SELECT gfx_id, item_id, obs_count, maps, subzones, verified_count, share "
            "FROM gfx_resource_candidates"
        ).fetchall()
        assert cands == [(100, 500, 1, 1, 1, 1, 1.0)]
        mapping = conn.execute(
            "SELECT gfx_id, item_id, status, confidence, source FROM gfx_resource_mapping"
        ).fetchall()
        assert mapping == [(100, 500, "CONFIRMED", 1.0, "auto")]
        assert conn.execute("SELECT COUNT(*) FROM gfx_mapping_conflicts").fetchone()[0] == 0
