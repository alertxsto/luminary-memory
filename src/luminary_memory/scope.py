"""Scope and lifecycle predicates shared by every retrieval path.

Scope filtering belongs in candidate generation, not as a post-processing
step.  Keeping the predicate in one small module prevents SQLite, pgvector,
graph, and fallback implementations from slowly acquiring different
isolation semantics.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

SCOPE_FIELDS = ("user_id", "workspace_id", "agent_id", "session_id")
_IDENTITY_FIELDS = ("user_id", "workspace_id", "agent_id")


SHARED = "shared"
_SHARED_FIELDS = ("workspace_id", "agent_id")


def scope_mode() -> str:
    """``user`` shares one memory across a user's workspaces and agents; else ``isolated``.

    Set with ``LUMINARY_SCOPE_MODE`` (process environment or ``~/.luminary/luminary.env``).
    """
    from luminary_memory.config import _settings_env

    env = _settings_env()
    value = env.get("LUMINARY_SCOPE_MODE")
    if value is None:
        value = _file_scope_mode(env)
    return "user" if value.strip().lower() == "user" else "isolated"


_file_cache: dict = {}


def _file_scope_mode(env) -> str:
    """The mode saved in luminary.env, for hosts that never load the file into the process
    environment. Cached by modification time because every scoped read asks."""
    from luminary_memory.config import CONFIG_FILE_ENV, _resolve_config_path, load_config_file

    # Resolving the path (expanduser) is the slow part and recall asks per row, so keep it
    # until the variables it reads change. The file itself is still checked by mtime below.
    key = (env.get(CONFIG_FILE_ENV, ""), os.environ.get("HOME"), os.environ.get("USERPROFILE"))
    if _file_cache.get("key") != key:
        _file_cache.clear()
        _file_cache.update(key=key, target=_resolve_config_path(None, env))
    target = _file_cache["target"]
    try:
        stamp = (str(target), target.stat().st_mtime_ns) if target else None
    except OSError:
        stamp = None
    if stamp is None:
        return ""
    if _file_cache.get("stamp") != stamp:
        loaded = {CONFIG_FILE_ENV: str(target)}
        load_config_file(target, environment=loaded)
        _file_cache.update(stamp=stamp, value=loaded.get("LUMINARY_SCOPE_MODE", ""))
    return _file_cache["value"]


class _Scope(dict):
    """A scope already normalized under one mode. Normalizing it again changes nothing, so a
    client bound to one mode keeps it however many times its scope is passed back through
    :func:`normalize_scope`, whatever mode the process environment names."""

    __slots__ = ()


def normalize_scope(scope: Mapping[str, Any] | None, *, mode: str | None = None) -> dict[str, str]:
    """Return non-empty identity fields with stable string values.

    Every read, write and match goes through here, so in ``user`` mode the workspace and
    agent collapse to one shared value for all of them at once. The caller's own identity
    checks keep using the raw scope; only storage and lookup keys change.

    ``mode`` (``isolated`` or ``user``) fixes the mode for this call; omitted, it follows
    :func:`scope_mode`. A scope this function returned is passed through unchanged.
    """
    if isinstance(scope, _Scope):
        return _Scope(scope)
    if not scope:
        return {}
    out: dict[str, str] = {}
    for field in SCOPE_FIELDS:
        value = scope.get(field)
        if value is not None and str(value).strip():
            out[field] = str(value)
    if "user_id" in out and (mode or scope_mode()) == "user":
        for field in _SHARED_FIELDS:
            if field in out:
                out[field] = SHARED
    return _Scope(out)


def scope_sql(
    scope: Mapping[str, Any] | None = None,
    *,
    alias: str = "",
    include_global: bool = False,
    active_only: bool = True,
    exact_session: bool = False,
) -> tuple[str, list[str]]:
    """Build a parameterized SQL predicate for a memory row.

    Missing identity fields match only absent fields, never arbitrary owners.
    ``include_global`` explicitly adds fully unowned rows to a scoped read.
    Omitted session is a wildcard only for a scoped durable-memory read.
    """
    normalized = normalize_scope(scope)
    prefix = f"{alias}." if alias else ""
    clauses: list[str] = []
    params: list[str] = []
    fields = SCOPE_FIELDS if exact_session or not normalized else _IDENTITY_FIELDS
    if normalized.get("session_id"):
        fields = SCOPE_FIELDS
    for field in fields:
        value = normalized.get(field)
        if value is None:
            clauses.append(f"({prefix}{field} IS NULL OR {prefix}{field} = '')")
        else:
            clauses.append(f"{prefix}{field} = ?")
            params.append(value)
    if not exact_session and normalized and "user_id" not in normalized:
        # Without a user identity, workspace paths are guessable; match nothing
        # rather than exposing unowned rows inside a guessed workspace. An
        # exact-session episode read stays exact: a missing user matches the
        # session's own rows whose user is also absent.
        return "1=0", []
    if normalized and include_global:
        global_clause = " AND ".join(
            f"({prefix}{field} IS NULL OR {prefix}{field} = '')"
            for field in SCOPE_FIELDS
        )
        clauses = [f"({' AND '.join(clauses)}) OR ({global_clause})"]
        clauses[0] = f"({clauses[0]})"
    if active_only:
        clauses.append(f"COALESCE({prefix}status, 'active') = 'active'")
    return (" AND ".join(clauses) or "1=1"), params


def memory_matches_scope(
    memory: Any,
    scope: Mapping[str, Any] | None = None,
    *,
    include_global: bool = False,
    active_only: bool = True,
) -> bool:
    """Python fallback equivalent of :func:`scope_sql`."""
    normalized = normalize_scope(scope)
    if active_only and str(getattr(memory, "status", "active") or "active") != "active":
        return False
    fields = SCOPE_FIELDS if not normalized or normalized.get("session_id") else _IDENTITY_FIELDS
    if normalized and "user_id" not in normalized:
        return False
    matches = all(
        (getattr(memory, field, None) in (None, "") if normalized.get(field) is None
         else str(getattr(memory, field, None)) == normalized[field])
        for field in fields
    )
    if matches:
        return True
    return bool(normalized and include_global and all(
        getattr(memory, field, None) in (None, "") for field in SCOPE_FIELDS
    ))
