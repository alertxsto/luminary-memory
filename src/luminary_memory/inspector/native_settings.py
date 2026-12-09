"""Editable settings for native hosts (pi, omp, OpenCode), stored in ``luminary.env``.

One file serves every native host, so a change made from any host's inspector applies to
all of them. Secrets are never editable here, and a value that the process environment
overrides is reported instead of silently ignored.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path

from luminary_memory.config import MAX_CONFIG_FILE_BYTES, Settings, _resolve_config_path
from luminary_memory.inspector.mutations import Conflict

# name -> (environment key, kind, extra)
_SPEC = {
    "scope_mode": ("LUMINARY_SCOPE_MODE", "choice", ("isolated", "user")),
    "ingest_llm": ("LUMINARY_INGEST_LLM", "bool", None),
    "llm_base_url": ("LUMINARY_LLM_BASE_URL", "url", None),
    "llm_model": ("LUMINARY_LLM_MODEL", "text", None),
    "token_budget": ("LUMINARY_TOKEN_BUDGET", "int", (256, 32768)),
    "max_memories": ("LUMINARY_MAX_MEMORIES", "int", (10, 1_000_000)),
}
_LOCK = threading.RLock()
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Z0-9_]+)\s*=(.*)$")


def _unquote(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" else value


def _validate(name: str, value):
    _, kind, extra = _SPEC[name]
    if kind == "bool":
        if type(value) is not bool:
            raise ValueError(f"{name} must be true or false")
        return "true" if value else "false"
    if kind == "int":
        low, high = extra
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{name} must be a whole number from {low} to {high}")
        return str(value)
    if kind == "choice":
        if value not in extra:
            raise ValueError(f"{name} must be one of: {', '.join(extra)}")
        return value
    if not isinstance(value, str) or len(value) > 2048 or "\n" in value or "\r" in value:
        raise ValueError(f"{name} must be a single line of text")
    if kind == "url" and value and not re.match(r"^https?://[^\s]+$", value):
        raise ValueError("llm_base_url must be an http(s) URL, or empty to clear it")
    return value.strip()


class NativeEnvSettingsAdapter:
    """Reads and writes the editable subset of ``~/.luminary/luminary.env``."""

    def __init__(self, path: str | os.PathLike[str] | None = None):
        self.path = _resolve_config_path(path, os.environ)

    def _file_values(self) -> dict[str, str]:
        if self.path is None:
            return {}
        try:
            if self.path.stat().st_size > MAX_CONFIG_FILE_BYTES:
                return {}
            text = self.path.read_text(encoding="utf-8-sig")
        except OSError:
            return {}
        out = {}
        for raw in text.splitlines():
            match = _LINE.match(raw) if not raw.lstrip().startswith("#") else None
            if match:
                out[match.group(1)] = _unquote(match.group(2))
        return out

    def read(self, context=None) -> dict:
        file_values = self._file_values()
        defaults = Settings()
        fallback = {"scope_mode": "isolated", "ingest_llm": defaults.ingest_llm,
                    "llm_base_url": defaults.llm_base_url, "llm_model": "",  # empty: the host model decides
                    "token_budget": defaults.token_budget, "max_memories": defaults.max_memories}
        values, overridden = {}, []
        for name, (env, kind, _extra) in _SPEC.items():
            # The process environment wins over the file, so show what is really in effect.
            raw = os.environ.get(env, file_values.get(env))
            if env in os.environ and os.environ[env] != file_values.get(env):
                overridden.append(name)
            if raw is None:
                values[name] = fallback[name]
                continue
            values[name] = (raw.strip().lower() in {"1", "true", "yes", "on"} if kind == "bool"
                            else int(raw) if kind == "int" and raw.strip().lstrip("-").isdigit()
                            else raw)
        revision = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
        editable = sorted(_SPEC) if self.path is not None else []
        return {
            "values": values, "revision": revision, "editable": editable,
            "secret_presence": {"llm_api_key": bool(os.environ.get("LUMINARY_LLM_API_KEY")),
                                "pg_dsn": bool(os.environ.get("LUMINARY_PG_DSN"))},
            "readiness": {
                "settings_file": str(self.path) if self.path else "disabled (LUMINARY_CONFIG_FILE=none)",
                "overridden_by_environment": sorted(overridden),
                "note": "Shared by every native host. Applies on the next memory call; restart a host "
                        "that keeps a long-lived process. Memories written under the other scope mode "
                        "stay stored and reappear if you switch back.",
                "privacy": "Enabling ingest_llm sends turn text to the LLM endpoint you configure, "
                           "which may be a third-party provider, and uses that endpoint's quota.",
            },
            "source": "native luminary.env; the API key is never editable here",
        }

    def check(self, current: dict, changes: dict) -> None:
        """Refuse a combination that would look enabled and save nothing."""
        after = {**current, **changes}
        if after.get("ingest_llm") is True and not str(after.get("llm_base_url") or "").strip():
            raise ValueError("LLM curation needs an endpoint on this host: set llm_base_url (and llm_model). "
                             "Only Hermes can use the agent's own model when it is empty.")

    def apply(self, context, changes: dict, expected_revision, *, on_external_effect) -> dict:
        if self.path is None:
            raise PermissionError("settings file is disabled")
        if not isinstance(changes, dict) or not changes or set(changes) - set(_SPEC):
            raise PermissionError("Unsupported setting")
        encoded = {_SPEC[name][0]: _validate(name, value) for name, value in changes.items()}
        with _LOCK:
            current = self.read(context)
            if current["revision"] != expected_revision:
                raise Conflict("Settings changed; refresh before saving")
            self.check(current["values"], changes)
            on_external_effect()
            try:
                lines = self.path.read_text(encoding="utf-8-sig").splitlines()
            except FileNotFoundError:
                lines = []
            seen = set()
            for index, raw in enumerate(lines):
                match = _LINE.match(raw) if not raw.lstrip().startswith("#") else None
                if match and match.group(1) in encoded:
                    lines[index] = f"{match.group(1)}={encoded[match.group(1)]}"
                    seen.add(match.group(1))
            lines += [f"{key}={value}" for key, value in encoded.items() if key not in seen]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".luminary-env-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write("\n".join(lines) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, 0o600)  # the file may also hold secrets
                Path(temporary).replace(self.path)
            finally:
                Path(temporary).unlink(missing_ok=True)
            return self.read(context)
