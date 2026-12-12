"""Shared scope is one profile's choice, not the process's.

One Hermes gateway can serve several profiles from a single process. A profile that picks
``scope_mode: user`` must change only what that profile reads and writes: another profile
with the default setting stays isolated, whatever order they start in and whatever the
process environment says.
"""

import getpass
import os
from pathlib import Path

import pytest

from luminary_memory.hermes.config import save_config
from luminary_memory.hermes.provider import LuminaryMemoryProvider

RULE = "Deploys go to the staging cluster first."
# Taken before HOME moves, so the tests reuse the downloaded model instead of fetching it again.
MODEL_CACHE = str(Path.home() / ".luminary" / "models")


@pytest.fixture(autouse=True)
def _clean_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LUMINARY_MODEL_CACHE", MODEL_CACHE)
    for name in ("LUMINARY_SCOPE_MODE", "LUMINARY_DB_PATH", "LUMINARY_USER_ID", "LUMINARY_CONFIG_FILE"):
        monkeypatch.delenv(name, raising=False)


def _profile(tmp_path, name, *, scope_mode=None, workspace="w", agent="a"):
    home = tmp_path / name
    home.mkdir()
    if scope_mode is not None:
        save_config({"scope_mode": scope_mode}, str(home))
    provider = LuminaryMemoryProvider()
    provider.initialize("s1", hermes_home=str(home), platform="cli", user_id="u",
                        agent_workspace=workspace, agent_identity=agent)
    return provider


def _stored_scope(provider):
    (row,) = provider._client.backend.all()
    return row.workspace_id, row.agent_id


def test_choosing_shared_scope_does_not_touch_the_process_environment(tmp_path):
    shared = _profile(tmp_path, "shared", scope_mode="user")
    assert "LUMINARY_SCOPE_MODE" not in os.environ
    shared.shutdown()


def test_a_default_profile_stays_isolated_after_another_profile_chose_shared(tmp_path):
    shared = _profile(tmp_path, "shared", scope_mode="user", workspace="w-shared")
    plain = _profile(tmp_path, "plain", workspace="w-plain")

    assert shared._resolve_db_path() == str(tmp_path / "home" / ".luminary" / "memory.db")
    assert shared._scope["user_id"] == getpass.getuser()
    assert plain._resolve_db_path() == str(tmp_path / "plain" / "luminary" / "memory.db")
    assert plain._scope["user_id"] == "u"
    assert plain.backup_paths() == []

    plain._handle_core_add({"content": RULE})
    assert _stored_scope(plain) == ("w-plain", "a")
    assert [m.content for m in plain._select_core_memories()] == [RULE]
    shared.shutdown()
    plain.shutdown()


def test_a_profile_started_before_the_shared_one_is_not_switched(tmp_path):
    plain = _profile(tmp_path, "plain", workspace="w-plain")
    shared = _profile(tmp_path, "shared", scope_mode="user", workspace="w-shared")

    plain._handle_core_add({"content": RULE})
    assert _stored_scope(plain) == ("w-plain", "a")
    assert [m.content for m in plain._select_core_memories()] == [RULE]
    shared.shutdown()
    plain.shutdown()


@pytest.mark.parametrize("configured", [None, "", "isolated"])
def test_a_profile_that_does_not_choose_shared_ignores_a_shared_environment(tmp_path, monkeypatch, configured):
    monkeypatch.setenv("LUMINARY_SCOPE_MODE", "user")
    plain = _profile(tmp_path, "plain", scope_mode=configured, workspace="w-plain")

    assert plain._resolve_db_path() == str(tmp_path / "plain" / "luminary" / "memory.db")
    assert plain._scope["user_id"] == "u"
    plain._handle_core_add({"content": RULE})
    assert _stored_scope(plain) == ("w-plain", "a")
    assert [m.content for m in plain._select_core_memories()] == [RULE]
    plain.shutdown()


def test_a_shared_profile_works_without_any_environment_setting(tmp_path):
    first = _profile(tmp_path, "first", scope_mode="user", workspace="w-one", agent="hermes")
    first._handle_core_add({"content": RULE})
    assert _stored_scope(first) == ("shared", "shared")
    assert [m.content for m in first._select_core_memories()] == [RULE]
    first.shutdown()

    # Another workspace and agent of the same user open the same store and read the same memory.
    second = _profile(tmp_path, "second", scope_mode="user", workspace="w-two", agent="other")
    assert second._resolve_db_path() == first._resolve_db_path()
    assert [m.content for m in second._select_core_memories()] == [RULE]
    second.shutdown()
