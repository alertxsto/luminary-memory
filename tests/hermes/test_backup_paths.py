"""T11: backup_paths — declare state outside HERMES_HOME."""

from luminary_memory.hermes.config import save_config
from luminary_memory.hermes.provider import LuminaryMemoryProvider


def test_backup_paths_default_empty(tmp_path):
    p = LuminaryMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), user_id="test-user",
                 agent_workspace="test-workspace", agent_identity="test")
    paths = p.backup_paths()
    assert paths == [], f"expected no backup paths for default config, got {paths}"
    p.shutdown()


def test_backup_paths_override_outside_home(tmp_path):
    outside = tmp_path.parent / "outside.db"
    p = LuminaryMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), user_id="test-user",
                 agent_workspace="test-workspace", agent_identity="test")
    p._config["db_path"] = str(outside)
    paths = p.backup_paths()
    assert paths == [str(outside)], f"expected [outside.db], got {paths}"
    p.shutdown()


def test_backup_paths_callable_without_initialize(tmp_path):
    p = LuminaryMemoryProvider()
    p._hermes_home = str(tmp_path)
    p._config["db_path"] = str(tmp_path.parent / "x.db")
    paths = p.backup_paths()
    assert paths == [str(tmp_path.parent / "x.db")]


def test_backup_paths_declare_the_shared_store_outside_hermes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LUMINARY_DB_PATH", raising=False)
    save_config({"scope_mode": "user"}, str(tmp_path / "h"))
    p = LuminaryMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path / "h"), platform="cli", user_id="u",
                 agent_workspace="w", agent_identity="a")
    assert p.backup_paths() == [str(tmp_path / "home" / ".luminary" / "memory.db")]
    p.shutdown()
