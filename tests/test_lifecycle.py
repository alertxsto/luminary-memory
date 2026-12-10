from datetime import UTC, datetime, timedelta

from luminary_memory.backends.sqlite import SQLiteBackend
from luminary_memory.config import Settings
from luminary_memory.lifecycle.cleanup import cleanup_expired
from luminary_memory.lifecycle.consolidate import consolidate
from luminary_memory.lifecycle.prune import prune
from luminary_memory.lifecycle.runner import run_lifecycle
from luminary_memory.types import Memory


def test_cleanup_removes_expired_and_keeps_valid(tmp_path):
    b = SQLiteBackend(str(tmp_path / "t.db"))
    expired = Memory(content="stale fact", ttl_seconds=10,
                     created_at=(datetime.now(UTC) - timedelta(hours=5)).isoformat())
    valid = Memory(content="fresh fact", ttl_seconds=3600,
                   created_at=datetime.now(UTC).isoformat())
    no_ttl = Memory(content="永恒 memory")
    b.add(expired)
    b.add(valid)
    b.add(no_ttl)
    removed = cleanup_expired(b)
    assert removed == 1
    assert b.count() == 2
    assert all(m.content != "stale fact" for m in b.all())


def test_cleanup_handles_no_expired(tmp_path):
    b = SQLiteBackend(str(tmp_path / "t.db"))
    b.add(Memory(content="persistent", ttl_seconds=3600))
    assert cleanup_expired(b) == 0
    assert b.count() == 1


def test_cleanup_skips_malformed_ttl_timestamp(tmp_path):
    """A corrupt legacy timestamp must not abort or delete a TTL row."""
    b = SQLiteBackend(str(tmp_path / "malformed-ttl.db"))
    mid = b.add(Memory(content="needs timestamp repair", ttl_seconds=1, created_at="not-a-date"))

    assert cleanup_expired(b) == 0
    assert b.get(mid) is not None


def test_safe_retention_reports_protected_overflow_and_is_scheduled(tmp_path):
    from luminary_memory.config import Settings
    from luminary_memory.lifecycle.runner import run_safe_retention

    backend = SQLiteBackend(str(tmp_path / "retention.db"))
    mid = backend.add(Memory(content="active evidence"))
    backend.add_evidence(mid, "one")
    backend.add_evidence(mid, "two")
    settings = Settings(evidence_max_rows=1)
    result = run_safe_retention(backend, settings)
    assert result["status"] == "completed"
    assert result["ledgers"]["memory_evidence"]["overflow"] == 1
    assert result["ledgers"]["memory_evidence"]["count"] == 2
    assert run_safe_retention(backend, settings)["status"] == "not_due"
    backend.close()


def test_cleanup_expires_at_exact_ttl_boundary(tmp_path):
    backend = SQLiteBackend(str(tmp_path / "boundary.db"))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    backend.add(Memory(content="expired exactly now", created_at=now.isoformat(), ttl_seconds=0))
    assert cleanup_expired(backend, now=now) == 1
    backend.close()


def test_cleanup_marks_claims_expired_before_hard_delete(tmp_path):
    b = SQLiteBackend(str(tmp_path / "expired-claim.db"))
    mid = b.add(
        Memory(
            content="temporary claim",
            ttl_seconds=1,
            created_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat(),
        )
    )
    b.add_claim(
        mid,
        {
            "subject": "project",
            "predicate": "phase",
            "object": "temporary",
            "evidence_quote": "temporary claim",
        },
    )

    assert cleanup_expired(b) == 1
    claim = b.conn.execute(
        "SELECT status, memory_id FROM claims WHERE subject = 'project'"
    ).fetchone()
    assert claim[0] == "expired"
    assert claim[1] is None


def test_consolidate_merges_exact_duplicates(tmp_path):
    b = SQLiteBackend(str(tmp_path / "t.db"))
    base = "postgres vector similarity search with pgvector is fast"
    m1 = Memory(content=base, tags=["database"], access_count=3)
    m2 = Memory(content=base, tags=["vector"], access_count=5)
    b.add(m1); b.add(m2)
    merged = consolidate(b, threshold=0.9)
    assert merged == 1
    assert b.count() == 1
    survivor = b.all()[0]
    assert survivor.access_count == 8
    assert set(survivor.tags) == {"database", "vector"}


def test_consolidate_rehomes_provenance_before_hard_delete(tmp_path):
    b = SQLiteBackend(str(tmp_path / "provenance.db"))
    content = "postgres vector similarity search with pgvector is fast"
    first = Memory(content=content, tags=["first"])
    second = Memory(content=content, tags=["second"])
    first_id = b.add(first)
    second_id = b.add(second)
    b.record_episode(f"memory:{first_id}", content, source="first")
    b.record_episode(f"memory:{second_id}", content, source="second")
    b.add_evidence(first_id, "first evidence", source_id="source:first")
    b.add_evidence(second_id, "second evidence", source_id="source:second")
    b.add_claim(
        second_id,
        {
            "subject": "project",
            "predicate": "uses",
            "object": "pgvector",
            "evidence_quote": content,
            "source_episode_id": f"memory:{second_id}",
        },
    )

    assert consolidate(b, threshold=0.9) == 1
    survivor_id = b.all()[0].id
    assert survivor_id == first_id
    assert b.conn.execute(
        "SELECT COUNT(*) FROM memory_evidence WHERE memory_id = ?", (survivor_id,)
    ).fetchone()[0] == 2
    assert b.conn.execute(
        "SELECT COUNT(*) FROM claims WHERE memory_id = ?", (survivor_id,)
    ).fetchone()[0] == 1
    assert b.conn.execute(
        "SELECT COUNT(*) FROM episodes WHERE id = ?", (f"memory:{second_id}",)
    ).fetchone()[0] == 1
    b.close()


def test_consolidate_keeps_distinct_memories(tmp_path):
    b = SQLiteBackend(str(tmp_path / "t.db"))
    b.add(Memory(content="postgres vector search very fast efficient"))
    b.add(Memory(content="cooking pasta with tomato sauce and basil"))
    merged = consolidate(b, threshold=0.9)
    assert merged == 0
    assert b.count() == 2


def test_prune_removes_low_importance_below_threshold(tmp_path):
    b = SQLiteBackend(str(tmp_path / "t.db"))
    b.add(Memory(content="forgettable note", importance=0.1, access_count=0))
    b.add(Memory(content="important decision", importance=0.9, access_count=0))
    b.add(Memory(content="another trivial fact", importance=0.05, access_count=0))
    removed = prune(b, min_importance=0.2)
    assert removed == 2
    assert b.count() == 1
    assert b.all()[0].content == "important decision"


def test_prune_respects_max_count_ceiling(tmp_path):
    b = SQLiteBackend(str(tmp_path / "t.db"))
    for i in range(5):
        b.add(Memory(content=f"note {i} with distinct suffix {i}", importance=0.5))
    removed = prune(b, min_importance=0.0, max_count=3)
    assert b.count() == 3
    assert removed == 2


def test_prune_applies_importance_cleanup_before_max_count_cap(tmp_path):
    b = SQLiteBackend(str(tmp_path / "prune-order.db"))
    for i in range(5):
        b.add(Memory(content=f"low value {i}", importance=0.1))
    for i in range(5):
        b.add(Memory(content=f"valuable fact {i}", importance=0.8))

    removed = prune(b, min_importance=0.2, max_count=3)

    assert removed == 7
    assert b.count() == 3
    assert all(memory.importance >= 0.8 for memory in b.all())


def test_runner_cleanup_consolidate_prune_orchestrator(tmp_path):
    from luminary_memory.api import MemoryClient

    class FakeE:
        def embed(self, t): return [0.1] * 384

    c = MemoryClient(db_path=str(tmp_path / "t.db"), engine=FakeE())
    from luminary_memory.types import Memory as MType
    expired = MType(content="expired soon", ttl_seconds=5,
                    created_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
                    embedding=[0.1] * 384)
    c.backend.add(expired)
    before = c.count()
    result = c.run_lifecycle()
    assert isinstance(result, dict)
    assert "cleanup" in result and "consolidate" in result and "prune" in result
    assert c.count() <= before


def _sem_backend(tmp_path, memories, name="sem.db"):
    """Real SQLiteBackend seeded with memories that carry explicit embeddings.

    Using the actual backend (not an in-memory stub) proves the embeddings
    survive the float32 blob round-trip through SQLite and that consolidate
    reads them back correctly for semantic merging.
    """
    b = SQLiteBackend(str(tmp_path / name))
    for m in memories:
        b.add(m)
    return b


def test_consolidate_semantic_keeps_different_content(tmp_path):
    """Similar embeddings do not authorize deleting different facts."""
    from luminary_memory.types import Memory
    # two vectors that are near-identical (cosine ~1.0) but texts share no tokens
    v = [1.0, 0.5, 0.25]
    m1 = Memory(content="deploy target is the staging cluster", embedding=v, access_count=0, tags=[])
    m2 = Memory(content="we ship to the production cluster now",
                embedding=[0.98, 0.5, 0.25], access_count=0, tags=[])
    b = _sem_backend(tmp_path, [m1, m2])
    merged = consolidate(b, semantic=True, semantic_threshold=0.9)
    assert merged == 0
    assert b.count() == 2


def test_consolidate_keeps_jaccard_near_duplicates_without_embeddings(tmp_path):
    """Token overlap does not authorize deleting different facts."""
    from luminary_memory.types import Memory
    m1 = Memory(content="postgres index tuning guide", embedding=None, access_count=0, tags=[])
    m2 = Memory(content="postgres index tuning guide for latency", embedding=None, access_count=0, tags=[])
    b = _sem_backend(tmp_path, [m1, m2])
    merged = consolidate(b, semantic=True, threshold=0.6)
    assert merged == 0
    assert b.count() == 2


def test_consolidate_semantic_keeps_unrelated(tmp_path):
    from luminary_memory.types import Memory
    m1 = Memory(content="deploy to staging", embedding=[1.0, 0.0], access_count=0, tags=[])
    m2 = Memory(content="user prefers dark mode", embedding=[0.0, 1.0], access_count=0, tags=[])
    b = _sem_backend(tmp_path, [m1, m2])
    merged = consolidate(b, semantic=True, semantic_threshold=0.9)
    assert merged == 0
    assert b.count() == 2


def test_consolidate_jaccard_mode_keeps_near_duplicates(tmp_path):
    """Even a low similarity threshold cannot authorize deletion."""
    from luminary_memory.types import Memory
    build = lambda: (Memory(content="alpha beta gamma delta", embedding=[1.0, 0.5],
                            access_count=0, tags=[]),
                     Memory(content="alpha beta gamma delta epsilon", embedding=[0.99, 0.5],
                            access_count=0, tags=[]))
    a1, a2 = build()
    b = _sem_backend(tmp_path, [a1, a2], "a.db")
    assert consolidate(b, semantic=False, threshold=0.7) == 0
    b1, b2 = build()
    b3 = _sem_backend(tmp_path, [b1, b2], "b.db")
    assert consolidate(b3, semantic=False, threshold=0.9) == 0


def test_consolidate_preserves_negated_facts_in_both_modes(tmp_path):
    for semantic in (True, False):
        b = _sem_backend(tmp_path, [
            Memory(content="the deployment is safe today", embedding=[1.0, 0.5]),
            Memory(content="the deployment is not safe today", embedding=[1.0, 0.5]),
        ], f"negated-{semantic}.db")
        assert consolidate(b, semantic=semantic, threshold=0.5) == 0
        assert len(b.all()) == 2
        b.close()


def test_consolidate_keeps_incompatible_duplicate_metadata(tmp_path):
    differences = [
        {"source": "another source"},
        {"source_id": "another source id"},
        {"claim_key": "another claim"},
        {"valid_from": "2025-01-01"},
        {"valid_to": "2030-01-01"},
        {"user_id": "another user"},
        {"evidence_quote": "different evidence"},
        {"metadata": {"value": "different"}},
    ]
    for index, fields in enumerate(differences):
        b = SQLiteBackend(str(tmp_path / f"incompatible-{index}.db"))
        b.add(Memory(content="identical fact"))
        b.add(Memory(content="identical fact", **fields))
        assert consolidate(b, semantic=False) == 0
        assert b.count() == 2
        b.close()


def test_consolidate_keeps_conflicting_structured_claims(tmp_path):
    b = SQLiteBackend(str(tmp_path / "claim-conflict.db"))
    first = b.add(Memory(content="the project has a release"))
    second = b.add(Memory(content="the project has a release"))
    for memory_id, value in ((first, "v1"), (second, "v2")):
        b.add_claim(memory_id, {
            "subject": "project", "predicate": "release", "object": value,
            "evidence_quote": "the project has a release",
        })
    assert consolidate(b) == 0
    assert b.count() == 2
    b.close()


def test_consolidate_keeps_both_rows_when_reference_transfer_fails(tmp_path, monkeypatch):
    b = SQLiteBackend(str(tmp_path / "failed-rehome.db"))
    first = b.add(Memory(content="identical fact"))
    second = b.add(Memory(content="identical fact"))
    b.add_evidence(second, "supporting evidence", source_id="source")

    def fail_rehome(source_id, target_id):
        raise RuntimeError("reference transfer failed")

    monkeypatch.setattr(b, "rehome_memory_references", fail_rehome)
    assert consolidate(b) == 0
    assert b.get(first) is not None
    assert b.get(second) is not None
    assert b.conn.execute(
        "SELECT COUNT(*) FROM memory_evidence WHERE memory_id = ?", (second,)
    ).fetchone()[0] == 1
    b.close()


def test_runner_env_semantic_false(monkeypatch, tmp_path):
    """LUMINARY_CONSOLIDATE_SEMANTIC=false disables semantic consolidation."""
    from luminary_memory.config import Settings
    monkeypatch.setenv("LUMINARY_CONSOLIDATE_SEMANTIC", "false")
    s = Settings()
    assert s.consolidate_semantic is False


def test_runner_env_semantic_default_true():
    from luminary_memory.config import Settings
    s = Settings()
    assert s.consolidate_semantic is True


def test_consolidate_degenerate_embedding_falls_back_jaccard(tmp_path):
    """All-equal embeddings carry no signal — must NOT merge unrelated text."""
    from luminary_memory.types import Memory
    v = [0.5] * 384  # degenerate: identical constant vector
    m1 = Memory(content="deploy target is the staging cluster", embedding=v, access_count=0, tags=[])
    m2 = Memory(content="user prefers dark mode", embedding=v, access_count=0, tags=[])
    b = _sem_backend(tmp_path, [m1, m2])
    merged = consolidate(b, semantic=True, semantic_threshold=0.85)
    assert merged == 0, "degenerate embeddings must not merge unrelated memories"
    assert b.count() == 2


def test_run_lifecycle_applies_max_memories_cap(tmp_path):
    """run_lifecycle must enforce the max_memories cap (regression: the cap
    was never passed to prune, so oversized stores never shrank)."""
    from luminary_memory.api import MemoryClient

    class _E:
        def embed(self, t): return [0.1, 0.1, 0.1]
        def embed_batch(self, ts): return [[0.1, 0.1, 0.1] for _ in ts]

    c = MemoryClient(db_path=str(tmp_path / "cap.db"), engine=_E())
    c.settings.max_memories = 5
    for i in range(10):
        c.ingest(f"fact number {i}", tags=["t"], source="test")
    assert c.count() == 10

    res = c.run_lifecycle()
    assert res.get("prune", 0) >= 5, f"expected prune to enforce cap, got {res}"
    assert c.count() <= 5, f"store must shrink to <=5, got {c.count()}"
    c.close()


def test_max_memories_env_var_maps_to_settings(monkeypatch):
    from luminary_memory.config import Settings
    monkeypatch.setenv("LUMINARY_MAX_MEMORIES", "250")
    assert Settings().max_memories == 250


def test_run_lifecycle_prunes_episode_and_event_ledgers(tmp_path):
    from luminary_memory.config import Settings
    from luminary_memory.lifecycle.runner import run_lifecycle

    b = SQLiteBackend(str(tmp_path / "ledger.db"))
    mid = b.add(Memory(content="ledger owner"))
    for i in range(5):
        b.record_episode(f"episode-{i}", f"content {i}", source="test")
        b.record_event("test_event", None, after={"i": i})
        b.add_evidence(mid, f"quote {i}", source_id=f"source-{i}")

    settings = Settings(
        episode_max_rows=2,
        event_max_rows=3,
        evidence_max_rows=2,
        importance_auto=False,
        consolidate_semantic=False,
    )
    result = run_lifecycle(b, settings)

    assert result["episodes_pruned"] == 3
    assert result["events_pruned"] == 2
    # Evidence that still supports an active record is provenance, not slack.
    assert result["evidence_pruned"] == 0
    assert b.conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] == 2
    assert b.conn.execute("SELECT COUNT(*) FROM memory_events").fetchone()[0] == 3
    assert b.conn.execute("SELECT COUNT(*) FROM memory_evidence").fetchone()[0] == 5
    status = b.ledger_status("memory_evidence", settings.evidence_max_rows)
    assert status["overflow"] == 3
    b.close()


def test_retention_prunes_evidence_of_a_retracted_record(tmp_path):
    from luminary_memory.config import Settings
    from luminary_memory.lifecycle.runner import run_lifecycle

    b = SQLiteBackend(str(tmp_path / "orphaned-evidence.db"))
    mid = b.add(Memory(content="withdrawn fact", status="deleted"))
    for i in range(4):
        b.add_evidence(mid, f"quote {i}")

    result = run_lifecycle(b, Settings(evidence_max_rows=1, importance_auto=False))

    assert result["evidence_pruned"] == 3
    assert b.conn.execute("SELECT COUNT(*) FROM memory_evidence").fetchone()[0] == 1
    b.close()


def test_ledger_retention_env_vars(monkeypatch):
    from luminary_memory.config import Settings

    monkeypatch.setenv("LUMINARY_EPISODE_MAX_ROWS", "123")
    monkeypatch.setenv("LUMINARY_EVENT_MAX_ROWS", "456")
    monkeypatch.setenv("LUMINARY_EVIDENCE_MAX_ROWS", "789")
    settings = Settings()
    assert settings.episode_max_rows == 123
    assert settings.event_max_rows == 456
    assert settings.evidence_max_rows == 789


def test_core_rule_survives_when_rule_importance_is_raised_later(tmp_path):
    b = SQLiteBackend(str(tmp_path / "t.db"))
    core_id = b.add(Memory(content="Always answer in Indonesian", tags=["core"], importance=0.9,
                           last_accessed_at="2025-01-01T00:00:00+00:00"))
    settings = Settings()
    settings.rule_importance = 0.95  # saved at the old 0.9 floor, now below the pin line
    run_lifecycle(b, settings=settings)
    assert b.get(core_id) is not None


def test_default_settings_do_not_cap_the_store(tmp_path, monkeypatch):
    """Luminary is sold as unlimited memory, so a lifecycle pass must not trim a big store
    unless the user sets max_memories (0 or unset means no cap)."""
    import random

    from luminary_memory.api import MemoryClient
    from luminary_memory.config import Settings

    monkeypatch.delenv("LUMINARY_MAX_MEMORIES", raising=False)
    assert not Settings().max_memories

    class _E:
        def embed(self, t): return [0.1] * 8
        def embed_batch(self, ts): return [[0.1] * 8 for _ in ts]

    c = MemoryClient(db_path=str(tmp_path / "nocap.db"), engine=_E())
    c.settings.consolidate_semantic = False
    rnd = random.Random(1)
    c.backend.add_many([
        Memory(content=f"distinct fact {i} {rnd.random()}", importance=0.5,
               embedding=[rnd.random() for _ in range(8)])
        for i in range(1100)
    ])

    c.run_lifecycle()

    assert c.count() == 1100
    c.close()


def test_the_inspector_accepts_zero_as_no_cap(tmp_path, monkeypatch):
    from luminary_memory.inspector.native_settings import _SPEC

    assert _SPEC["max_memories"][2][0] == 0
