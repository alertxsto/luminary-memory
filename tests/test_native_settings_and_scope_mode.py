"""Native hosts get editable settings, and a user can share memory across workspaces."""
import stat
from types import SimpleNamespace

import pytest

from luminary_memory.inspector.mutations import Conflict
from luminary_memory.inspector.native_settings import NativeEnvSettingsAdapter
from luminary_memory.scope import memory_matches_scope, normalize_scope


@pytest.fixture
def adapter(tmp_path, monkeypatch):
    for key in ("LUMINARY_SCOPE_MODE", "LUMINARY_INGEST_LLM", "LUMINARY_LLM_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "luminary.env"
    return NativeEnvSettingsAdapter(path), path


def _apply(adapter, changes):
    state = adapter.read()
    return adapter.apply(None, changes, state["revision"], on_external_effect=lambda: None)


def test_every_native_host_sees_editable_settings(adapter):
    state = adapter[0].read()
    assert {"scope_mode", "ingest_llm", "llm_base_url", "llm_model"} <= set(state["editable"])
    assert "llm_api_key" not in state["editable"]
    assert state["values"]["scope_mode"] == "isolated"


def test_apply_writes_the_shared_env_file_and_keeps_other_lines(adapter):
    adapter, path = adapter
    path.write_text("# my settings\nLUMINARY_LLM_API_KEY=secret\nLUMINARY_TOKEN_BUDGET=1000\n")
    state = _apply(adapter, {"scope_mode": "user", "ingest_llm": True, "llm_base_url": "https://llm.example/v1", "token_budget": 2000})
    text = path.read_text()
    assert "# my settings" in text and "LUMINARY_LLM_API_KEY=secret" in text
    assert "LUMINARY_SCOPE_MODE=user" in text and "LUMINARY_INGEST_LLM=true" in text
    assert text.count("LUMINARY_TOKEN_BUDGET") == 1 and "LUMINARY_TOKEN_BUDGET=2000" in text
    assert state["values"]["scope_mode"] == "user" and state["values"]["token_budget"] == 2000
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_stale_revision_is_rejected_and_nothing_is_written(adapter):
    adapter, path = adapter
    stale = adapter.read()["revision"]
    _apply(adapter, {"token_budget": 500})
    before = path.read_text()
    with pytest.raises(Conflict):
        adapter.apply(None, {"token_budget": 900}, stale, on_external_effect=lambda: None)
    assert path.read_text() == before


@pytest.mark.parametrize("changes", [
    {"llm_api_key": "x"},                       # secrets are never editable
    {"scope_mode": "everyone"},
    {"token_budget": 5},
    {"ingest_llm": "yes"},
    {"llm_base_url": "ftp://example.test"},
    {"llm_model": "a\nLUMINARY_LLM_API_KEY=stolen"},  # no line injection
])
def test_invalid_or_unsafe_changes_are_refused(adapter, changes):
    adapter, path = adapter
    with pytest.raises((ValueError, PermissionError)):
        _apply(adapter, changes)
    assert not path.exists()


def test_a_process_environment_override_is_reported(adapter, monkeypatch):
    adapter, _ = adapter
    _apply(adapter, {"scope_mode": "user"})
    monkeypatch.setenv("LUMINARY_SCOPE_MODE", "isolated")
    assert adapter.read()["readiness"]["overridden_by_environment"] == ["scope_mode"]


def test_disabled_settings_file_exposes_nothing_editable(monkeypatch):
    monkeypatch.setenv("LUMINARY_CONFIG_FILE", "none")
    assert NativeEnvSettingsAdapter().read()["editable"] == []


def _row(**scope):
    values = {"status": "active", "user_id": None, "workspace_id": None, "agent_id": None, "session_id": None}
    return SimpleNamespace(**{**values, **scope})


def test_isolated_mode_keeps_workspaces_and_agents_apart(monkeypatch):
    monkeypatch.delenv("LUMINARY_SCOPE_MODE", raising=False)
    stored = _row(user_id="u", workspace_id="/a", agent_id="pi")
    assert memory_matches_scope(stored, {"user_id": "u", "workspace_id": "/a", "agent_id": "pi"})
    assert not memory_matches_scope(stored, {"user_id": "u", "workspace_id": "/b", "agent_id": "omp"})


def test_user_mode_shares_one_memory_across_workspaces_and_agents(monkeypatch):
    monkeypatch.setenv("LUMINARY_SCOPE_MODE", "user")
    written = normalize_scope({"user_id": "u", "workspace_id": "/a", "agent_id": "pi"})
    elsewhere = {"user_id": "u", "workspace_id": "/b", "agent_id": "omp"}
    assert normalize_scope(elsewhere) == written
    stored = _row(**written)
    assert memory_matches_scope(stored, elsewhere)
    # ...but never across users.
    assert not memory_matches_scope(stored, {**elsewhere, "user_id": "someone-else"})


def test_inspector_identity_resolves_under_shared_scope(tmp_path, monkeypatch):
    from luminary_memory import MemoryClient
    from luminary_memory.config import Settings
    from luminary_memory.inspector.identity import resolve_context

    monkeypatch.setenv("LUMINARY_SCOPE_MODE", "user")
    client = MemoryClient(settings=Settings(db_path=str(tmp_path / "m.db")),
                          scope={"user_id": "me", "workspace_id": str(tmp_path), "agent_id": "pi"})
    context = resolve_context(client, {
        "user_id": "me", "workspace": str(tmp_path), "workspace_id": str(tmp_path),
        "agent_id": "pi", "session_id": "s", "host_id": "h", "profile_id": "default",
    }, initialize=True)
    assert context.user_id == "me"
    with pytest.raises(PermissionError):
        resolve_context(client, {
            "user_id": "someone-else", "workspace": str(tmp_path), "workspace_id": str(tmp_path),
            "agent_id": "pi", "session_id": "s", "host_id": "h", "profile_id": "default",
        })


def test_scope_mode_follows_luminary_env_for_hosts_that_do_not_load_it(tmp_path, monkeypatch):
    from luminary_memory.scope import scope_mode

    path = tmp_path / "luminary.env"
    monkeypatch.setenv("LUMINARY_CONFIG_FILE", str(path))
    monkeypatch.delenv("LUMINARY_SCOPE_MODE", raising=False)
    assert scope_mode() == "isolated"
    path.write_text("LUMINARY_SCOPE_MODE=user\n")
    assert scope_mode() == "user"
    monkeypatch.setenv("LUMINARY_SCOPE_MODE", "isolated")  # the process environment still wins
    assert scope_mode() == "isolated"


def test_settings_show_the_process_environment_value_that_is_in_effect(adapter, monkeypatch):
    monkeypatch.setenv("LUMINARY_SCOPE_MODE", "user")
    state = adapter[0].read()
    assert state["values"]["scope_mode"] == "user"
    assert "scope_mode" in state["readiness"]["overridden_by_environment"]


def test_curation_needs_an_endpoint_on_a_host_that_cannot_use_its_own_model(adapter, monkeypatch):
    monkeypatch.delenv("LUMINARY_LLM_BASE_URL", raising=False)
    adapter, path = adapter
    with pytest.raises(ValueError, match="needs an endpoint"):
        _apply(adapter, {"ingest_llm": True})
    assert not path.exists()  # nothing was written
    _apply(adapter, {"ingest_llm": True, "llm_base_url": "https://llm.example/v1"})  # together is fine
    assert adapter.read()["values"]["ingest_llm"] is True


def test_scope_mode_lookup_is_cheap_enough_to_run_per_row(tmp_path, monkeypatch):
    # Recall checks scope for every candidate row (80,000 times on a 20,000-memory
    # store). Resolving the settings path each time cost 60 microseconds a call.
    from pathlib import Path

    monkeypatch.delenv("LUMINARY_SCOPE_MODE", raising=False)
    monkeypatch.setenv("LUMINARY_CONFIG_FILE", str(tmp_path / "luminary.env"))
    (tmp_path / "luminary.env").write_text("LUMINARY_SCOPE_MODE=user\n")
    calls = []
    real = Path.expanduser
    monkeypatch.setattr(Path, "expanduser", lambda self: calls.append(1) or real(self))

    for _ in range(500):
        assert normalize_scope({"user_id": "u", "workspace_id": "w"})["workspace_id"] == "shared"

    assert len(calls) < 5, len(calls)
