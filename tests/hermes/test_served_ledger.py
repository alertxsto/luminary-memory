"""A recalled memory enters a session's context once; it is eligible again only after the
context is rebuilt. Hermes replays an injected block on later turns, so repeating it
would only duplicate it."""

from types import SimpleNamespace

from luminary_memory.hermes.config import save_config
from luminary_memory.hermes.provider import LuminaryMemoryProvider


def _provider(tmp_path):
    p = LuminaryMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli", user_id="u",
                 agent_workspace="w", agent_identity="a")
    return p


def _memory(mid, content):
    return SimpleNamespace(id=mid, content=content, importance=0.5, tags=[])


DEPLOY = _memory(1, "Deploys go to the staging cluster first.")
TESTS = _memory(2, "Run the test suite with make test.")


def test_a_memory_is_injected_once_per_session(tmp_path):
    p = _provider(tmp_path)
    assert "staging cluster" in p._format_recall_block([DEPLOY], [0.9])
    assert p._format_recall_block([DEPLOY], [0.9]) == ""
    p.shutdown()


def test_a_new_memory_is_still_injected_alongside_a_served_one(tmp_path):
    p = _provider(tmp_path)
    p._format_recall_block([DEPLOY], [0.9])
    block = p._format_recall_block([DEPLOY, TESTS], [0.9, 0.8])
    assert "make test" in block
    assert "staging cluster" not in block
    assert "skipped as duplicates" not in block  # served earlier is not reported as noise
    p.shutdown()


def test_same_text_under_a_new_id_is_not_served_twice(tmp_path):
    p = _provider(tmp_path)
    p._format_recall_block([DEPLOY], [0.9])
    assert p._format_recall_block([_memory(99, DEPLOY.content)], [0.9]) == ""
    p.shutdown()


def test_compression_makes_served_memories_eligible_again(tmp_path):
    p = _provider(tmp_path)
    p._format_recall_block([DEPLOY], [0.9])
    p.on_pre_compress([])
    assert "staging cluster" in p._format_recall_block([DEPLOY], [0.9])
    p.shutdown()


def test_switching_session_makes_served_memories_eligible_again(tmp_path):
    p = _provider(tmp_path)
    p._format_recall_block([DEPLOY], [0.9])
    p.on_session_switch("s2")
    assert "staging cluster" in p._format_recall_block([DEPLOY], [0.9])
    p.shutdown()


def test_all_served_is_reported_so_no_filler_context_is_added(tmp_path):
    p = _provider(tmp_path)
    p._format_recall_block([DEPLOY], [0.9])
    assert p._recall_suppressed is False
    p._format_recall_block([DEPLOY], [0.9])
    assert p._recall_suppressed is True
    p.shutdown()


# Core is the DB-backed MEMORY.md: in the system prompt once, not replayed every turn.
RULE = "Always answer in Indonesian."


def test_core_in_the_system_prompt_is_not_repeated_in_every_turn(tmp_path):
    p = _provider(tmp_path)
    p._handle_core_add({"content": RULE})
    assert RULE in p.system_prompt_block()
    for _ in range(3):
        assert RULE not in (p.prefetch("capital of France?", "s1") or "")
    p.shutdown()


def test_core_added_mid_session_is_sent_once_then_not_again(tmp_path):
    p = _provider(tmp_path)
    p.system_prompt_block()
    p._handle_core_add({"content": RULE})
    assert RULE in p.prefetch("anything", "s1")
    assert RULE not in (p.prefetch("anything else", "s1") or "")
    p.shutdown()


def test_core_returns_when_a_new_session_has_no_system_prompt_copy(tmp_path):
    p = _provider(tmp_path)
    p._handle_core_add({"content": RULE})
    p.system_prompt_block()
    p.on_session_switch("s2", parent_session_id="s1")
    assert RULE in p.prefetch("hello", "s2")
    p.shutdown()


def test_shared_scope_opens_the_store_and_user_the_native_hosts_use(tmp_path, monkeypatch):
    import getpass
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LUMINARY_DB_PATH", raising=False)
    monkeypatch.delenv("LUMINARY_USER_ID", raising=False)
    save_config({"scope_mode": "user"}, str(tmp_path / "h"))
    p = LuminaryMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path / "h"), platform="cli", user_id="default",
                 agent_workspace="w", agent_identity="hermes")
    assert p._resolve_db_path() == str(tmp_path / "home" / ".luminary" / "memory.db")
    assert p._scope["user_id"] == getpass.getuser()
    p.shutdown()


def test_isolated_scope_keeps_the_hermes_profile_store(tmp_path):
    p = _provider(tmp_path)
    assert p._resolve_db_path() == str(tmp_path / "luminary" / "memory.db")
    assert p._scope["user_id"] == "u"
    p.shutdown()


def test_core_written_in_hermes_reaches_pi_under_shared_scope(tmp_path, monkeypatch):
    import json

    from luminary_memory.integrations import dispatch

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LUMINARY_DB_PATH", raising=False)
    monkeypatch.delenv("LUMINARY_USER_ID", raising=False)
    save_config({"scope_mode": "user"}, str(tmp_path / "h"))
    p = LuminaryMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path / "h"), platform="cli", user_id="default",
                 agent_workspace="w", agent_identity="hermes")
    p._handle_core_add({"content": RULE})
    p.shutdown()

    # pi is its own process, and it follows the shared scope its own environment names.
    monkeypatch.setenv("LUMINARY_SCOPE_MODE", "user")
    project = tmp_path / "project"
    project.mkdir()
    identity = {"agent": "pi", "workspace": str(project), "session_id": "pi-1"}
    monkeypatch.setenv("LUMINARY_BRIDGE_CONTEXT", json.dumps(identity))
    reply = dispatch({"agent": "pi", "action": "core", "workspace": str(project), "session_id": "pi-1"})
    assert [m["content"] for m in reply["memories"]] == [RULE]
