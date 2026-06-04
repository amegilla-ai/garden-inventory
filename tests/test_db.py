"""T-03 acceptance: migrations create the schema, rerun is a no-op, FTS works."""

from garden_inventory.db import connect, migrate

EXPECTED_TABLES = {
    "videos", "runs", "locations", "location_segments", "mentions",
    "location_events", "plants", "candidates", "discourse_clusters",
    "known_corrections", "lookup_cache", "plant_observations",
    "plantnet_candidates", "plantnet_quota", "plantnet_queue",
    "plant_presence", "inventory_state", "count_conflicts", "plant_merges",
    "placements", "jobs", "schema_version", "observation_photos",
    "app_settings",
    # renders / render_labels / compilations / compilation_items were created
    # in 0001 and dropped in 0006 (render pipeline cut, 2026-05-17).
    # observation_photos added in 0008 (user photos on observations, T-61).
    # app_settings added in 0009 (per-installation values, T-63).
}


def _table_names(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'search_fts%'"
    ).fetchall()
    return {r[0] for r in rows}


def test_migrate_creates_all_tables(tmp_path):
    db = tmp_path / "garden.db"
    applied = migrate(db)
    assert applied == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    conn = connect(db)
    try:
        assert _table_names(conn) == EXPECTED_TABLES
    finally:
        conn.close()


def test_rerun_is_noop(tmp_path):
    db = tmp_path / "garden.db"
    assert migrate(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert migrate(db) == []  # nothing new applied


def test_known_genera_view_exists(tmp_path):
    db = tmp_path / "garden.db"
    migrate(db)
    conn = connect(db)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='view' AND name='known_genera'"
        ).fetchone()
        assert row is not None
    finally:
        conn.close()


def test_fts_search_matches(tmp_path):
    db = tmp_path / "garden.db"
    migrate(db)
    conn = connect(db)
    try:
        conn.execute("INSERT INTO videos(id, sha256, filename) VALUES (1,'abc','v.mp4')")
        conn.execute("INSERT INTO runs(id, video_id, status) VALUES (1,1,'live')")
        conn.execute("INSERT INTO plants(id, genus) VALUES (1,'Lavandula')")
        conn.execute(
            "INSERT INTO plant_observations(id, run_id, plant_id, count, source, notes) "
            "VALUES (1,1,1,3,'transcript','blooming early near the south wall')"
        )
        conn.commit()
        hit = conn.execute(
            "SELECT ref_id FROM search_fts WHERE search_fts MATCH 'blooming'"
        ).fetchall()
        assert [r[0] for r in hit] == [1]
        miss = conn.execute(
            "SELECT ref_id FROM search_fts WHERE search_fts MATCH 'wilting'"
        ).fetchall()
        assert miss == []
    finally:
        conn.close()


def test_fts_update_trigger_resyncs(tmp_path):
    db = tmp_path / "garden.db"
    migrate(db)
    conn = connect(db)
    try:
        conn.execute("INSERT INTO videos(id, sha256, filename) VALUES (1,'abc','v.mp4')")
        conn.execute("INSERT INTO runs(id, video_id, status) VALUES (1,1,'live')")
        conn.execute("INSERT INTO plants(id, genus) VALUES (1,'Rosa')")
        conn.execute(
            "INSERT INTO plant_observations(id, run_id, plant_id, count, source, notes) "
            "VALUES (1,1,1,1,'transcript','original text')"
        )
        conn.execute("UPDATE plant_observations SET notes='revised wording' WHERE id=1")
        conn.commit()
        assert conn.execute(
            "SELECT count(*) FROM search_fts WHERE search_fts MATCH 'revised'"
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT count(*) FROM search_fts WHERE search_fts MATCH 'original'"
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_mention_fts_insert_and_delete(tmp_path):
    db = tmp_path / "garden.db"
    migrate(db)
    conn = connect(db)
    try:
        conn.execute("INSERT INTO videos(id, sha256, filename) VALUES (1,'abc','v.mp4')")
        conn.execute("INSERT INTO runs(id, video_id, status) VALUES (1,1,'live')")
        conn.execute(
            "INSERT INTO mentions(id, run_id, spoken_text, forms, reference, "
            "contains_identity_claim, ordinal) "
            "VALUES (1,1,'that tall bottle tree by the fence','{}','{}',1,1)"
        )
        conn.commit()
        hit = conn.execute(
            "SELECT kind, ref_id FROM search_fts WHERE search_fts MATCH 'bottle'"
        ).fetchall()
        assert [(r[0], r[1]) for r in hit] == [("mention", 1)]

        conn.execute("DELETE FROM mentions WHERE id=1")
        conn.commit()
        assert conn.execute(
            "SELECT count(*) FROM search_fts WHERE search_fts MATCH 'bottle'"
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_fts_search_distinguishes_kinds(tmp_path):
    db = tmp_path / "garden.db"
    migrate(db)
    conn = connect(db)
    try:
        conn.execute("INSERT INTO videos(id, sha256, filename) VALUES (1,'abc','v.mp4')")
        conn.execute("INSERT INTO runs(id, video_id, status) VALUES (1,1,'live')")
        conn.execute("INSERT INTO plants(id, genus) VALUES (1,'Salvia')")
        conn.execute(
            "INSERT INTO mentions(id, run_id, spoken_text, forms, reference, "
            "contains_identity_claim, ordinal) "
            "VALUES (1,1,'lavender along the path','{}','{}',1,1)"
        )
        conn.execute(
            "INSERT INTO plant_observations(id, run_id, plant_id, count, source, notes) "
            "VALUES (1,1,1,2,'transcript','lavender looking healthy')"
        )
        conn.commit()
        rows = conn.execute(
            "SELECT kind FROM search_fts WHERE search_fts MATCH 'lavender' ORDER BY kind"
        ).fetchall()
        assert [r[0] for r in rows] == ["mention", "observation"]
    finally:
        conn.close()


def test_plants_triple_uniqueness_null_aware(tmp_path):
    db = tmp_path / "garden.db"
    migrate(db)
    conn = connect(db)
    try:
        conn.execute("INSERT INTO plants(genus, species) VALUES ('Tulipa', NULL)")
        conn.commit()
        # Same genus, species still NULL -> duplicate, must fail.
        import sqlite3
        try:
            conn.execute("INSERT INTO plants(genus, species) VALUES ('Tulipa', NULL)")
            conn.commit()
            raised = False
        except sqlite3.IntegrityError:
            raised = True
        assert raised
        # Distinct species -> allowed.
        conn.execute("INSERT INTO plants(genus, species) VALUES ('Tulipa', 'gesneriana')")
        conn.commit()
    finally:
        conn.close()
