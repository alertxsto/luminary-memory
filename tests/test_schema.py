import sqlite3

from luminary_memory.schema import init_schema


def test_fts_trigger_syncs_content(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    init_schema(conn)
    conn.execute(
        "INSERT INTO memories (content) VALUES (?)", ("hello world token",))
    conn.commit()
    row = conn.execute(
        "SELECT COUNT(*) FROM memories_fts WHERE memories_fts MATCH 'world'").fetchone()
    assert row[0] == 1
    conn.close()


def test_init_schema_rebuilds_fts_for_upgraded_db(tmp_path):
    """A DB created before the FTS5 table existed gets its keyword index rebuilt.

    Regression: rows that predate the FTS virtual table are never indexed by
    the triggers, so keyword search silently returned zero hits. init_schema
    must detect the upgrade and run an FTS 'rebuild' once.
    """
    db = tmp_path / "upgrade.db"
    # Old schema (matches the production memories table that predates the FTS5
    # virtual table): rows populated, no FTS table yet.
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT, tags TEXT DEFAULT '[]')")
    conn.executemany("INSERT INTO memories (content, tags) VALUES (?, '[]')",
                     [("alpha beta marker",), ("gamma delta marker",)])
    conn.commit()
    conn.close()

    # Upgrade: running init_schema creates the FTS table and must rebuild it.
    conn = sqlite3.connect(db)
    init_schema(conn)
    n = conn.execute(
        "SELECT COUNT(*) FROM memories_fts WHERE memories_fts MATCH '\"marker\"'").fetchone()[0]
    assert n == 2, f"pre-existing rows must be keyword-searchable after upgrade, got {n}"
    conn.close()


def test_init_schema_rebuild_is_idempotent_and_cheap_on_reopen(tmp_path):
    """Subsequent opens must not touch the FTS index again (no spurious rebuild)."""
    db = tmp_path / "reopen.db"
    conn = sqlite3.connect(db)
    init_schema(conn)
    conn.execute("INSERT INTO memories (content) VALUES (?)", ("hello world",))
    conn.commit()
    conn.close()

    conn = sqlite3.connect(db)
    init_schema(conn)  # second open — FTS table already exists
    n = conn.execute(
        "SELECT COUNT(*) FROM memories_fts WHERE memories_fts MATCH 'world'").fetchone()[0]
    assert n == 1, f"reopen must keep the FTS index in sync, got {n}"
    conn.close()


def test_legacy_update_trigger_migrates_without_recursive_fts_corruption(tmp_path):
    from luminary_memory.backends.sqlite import SQLiteBackend

    path = tmp_path / "legacy-update.db"
    conn = sqlite3.connect(path)
    init_schema(conn)
    conn.execute("INSERT INTO memories(content, tags) VALUES (?, ?)", ("legacycontenttoken", '["oldtagtoken"]'))
    conn.executescript("""
        DROP TRIGGER memories_au;
        CREATE TRIGGER memories_au AFTER UPDATE ON memories BEGIN
            INSERT INTO memories_fts(memories_fts, rowid, content, tags)
            VALUES ('delete', old.id, old.content, old.tags);
            INSERT INTO memories_fts(rowid, content, tags)
            VALUES (new.id, new.content, new.tags);
        END;
    """)
    # An older recursive trigger could leave the derived index out of sync.
    conn.execute("INSERT INTO memories_fts(memories_fts) VALUES ('delete-all')")
    conn.commit()
    conn.close()

    backend = SQLiteBackend(str(path))
    try:
        memory = backend.keyword_search("legacycontenttoken")[0][0]
        memory.tags = ["newtagtoken"]
        backend.update(memory)
        assert memory.revision == 2
        assert backend.keyword_search("oldtagtoken") == []
        assert [row.id for row, _ in backend.keyword_search("newtagtoken")] == [memory.id]
        memory.content = "replacementcontenttoken"
        backend.update(memory)
        assert memory.revision == 3
        assert backend.keyword_search("legacycontenttoken") == []
        assert [row.id for row, _ in backend.keyword_search("replacementcontenttoken")] == [memory.id]
        memory.access_count += 1
        backend.update(memory)
        assert memory.revision == 3
        backend.conn.execute("INSERT INTO memories_fts(memories_fts, rank) VALUES ('integrity-check', 1)")
    finally:
        backend.close()


def test_reopening_a_clean_db_runs_no_full_table_scans(tmp_path):
    # Every request opens a new connection and runs init_schema, so anything that reads every
    # row here is a per-request cost that grows with the store (180 ms at 50,000 memories).
    path = tmp_path / "clean.db"
    first = sqlite3.connect(path)
    init_schema(first)
    first.close()

    conn = sqlite3.connect(path)
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    init_schema(conn)

    assert not [sql for sql in seen if "GROUP BY" in sql and "content_hash" in sql]
    plan = conn.execute(
        "EXPLAIN QUERY PLAN SELECT id, content FROM memories WHERE content_hash IS NULL"
    ).fetchall()
    assert any("idx_memories_hash_missing" in row[3] for row in plan), plan
    conn.close()


def test_legacy_db_with_duplicates_is_still_deduplicated_on_first_open(tmp_path):
    conn = sqlite3.connect(tmp_path / "legacy.db")
    init_schema(conn)
    conn.execute("DROP INDEX uq_memories_active_scope_hash")
    for _ in range(2):
        conn.execute(
            "INSERT INTO memories (content, content_hash, user_id, workspace_id, agent_id) "
            "VALUES ('same fact', 'h1', 'u', 'w', 'a')"
        )
    conn.commit()

    init_schema(conn)

    assert conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 1
    assert conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'uq_memories_active_scope_hash'"
    ).fetchone()
    conn.close()


def test_row_without_a_hash_is_backfilled_after_the_index_exists(tmp_path):
    conn = sqlite3.connect(tmp_path / "late.db")
    init_schema(conn)
    conn.execute("INSERT INTO memories (content) VALUES ('written by an older version')")
    conn.commit()

    init_schema(conn)

    assert conn.execute("SELECT content_hash FROM memories").fetchone()[0]
    conn.close()
