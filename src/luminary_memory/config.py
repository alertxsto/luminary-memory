from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping, MutableMapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CONFIG_FILE_ENV = "LUMINARY_CONFIG_FILE"
MAX_CONFIG_FILE_BYTES = 256 * 1024
_CONFIG_KEY = re.compile(r"LUMINARY_[A-Z0-9_]+")
_DISABLED_CONFIG_VALUES = {"0", "false", "none", "off", "-"}
_settings_environment: ContextVar[Mapping[str, str] | None] = ContextVar(
    "luminary_settings_environment", default=None
)


def _settings_env() -> Mapping[str, str]:
    environment = _settings_environment.get()
    return os.environ if environment is None else environment


def _env_bool(name: str, default: bool = False) -> bool:
    v = _settings_env().get(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    v = _settings_env().get(name)
    if v is None or not v.strip():
        return default
    try:
        return int(v)
    except ValueError:
        logger.warning("invalid int for %s=%r — using default %s", name, v, default)
        return default


def _env_float(name: str, default: float) -> float:
    v = _settings_env().get(name)
    if v is None or not v.strip():
        return default
    try:
        return float(v)
    except ValueError:
        logger.warning("invalid float for %s=%r — using default %s", name, v, default)
        return default


def _env_list(name: str, default: list[str] | None = None) -> list[str]:
    v = _settings_env().get(name)
    if v is None or not v.strip():
        return list(default or [])
    return [p.strip() for p in v.split(",") if p.strip()]


def default_config_path() -> Path:
    """Return the default file used by native integrations and the CLI."""
    return Path.home() / ".luminary" / "luminary.env"


def _resolve_config_path(
    path: str | os.PathLike[str] | None, environment: Mapping[str, str]
) -> Path | None:
    if path is not None:
        return Path(path).expanduser()
    raw = environment.get(CONFIG_FILE_ENV, "").strip()
    if raw and raw.lower() in _DISABLED_CONFIG_VALUES:
        return None
    return Path(raw).expanduser() if raw else default_config_path()


def load_config_file(
    path: str | os.PathLike[str] | None = None,
    *,
    override: bool = False,
    environment: MutableMapping[str, str] | None = None,
    fail_on_error: bool = False,
) -> Path | None:
    """Load ``LUMINARY_*`` settings into the supplied environment, or ``os.environ``.

    Native agent integrations and the CLI call this before constructing
    :class:`Settings`, so operators can keep durable settings (including an LLM
    curation endpoint) in one editable file instead of host-specific shell
    configuration. Precedence is process environment > config file > built-in
    default, unless ``override`` is true.

    The default file is ``~/.luminary/luminary.env``. Set
    ``LUMINARY_CONFIG_FILE`` to another path, or to ``none``/``off`` to disable
    file loading. Only keys matching ``LUMINARY_*`` are applied; values are
    never logged. Native provenance (``LUMINARY_BRIDGE_SOURCE``) and inspector
    control channels (``LUMINARY_INSPECTOR_*``) are process-only. If
    ``fail_on_error`` is true, an unreadable, oversized, or explicitly missing
    file raises instead of silently falling back.
    """
    environment = os.environ if environment is None else environment
    target = _resolve_config_path(path, environment)
    if target is None:
        return None
    configured = environment.get(CONFIG_FILE_ENV, "").strip()
    explicit = path is not None or bool(configured)
    try:
        if target.stat().st_size > MAX_CONFIG_FILE_BYTES:
            logger.warning(
                "Luminary config file exceeds %d bytes: %s",
                MAX_CONFIG_FILE_BYTES,
                target,
            )
            if fail_on_error:
                raise RuntimeError("Luminary config file exceeds size limit")
            return None
        text = target.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        if explicit:
            logger.warning("Luminary config file not found: %s", target)
            if fail_on_error:
                raise RuntimeError("Luminary config file not found") from None
        return None
    except OSError as exc:
        logger.warning("Unable to read Luminary config file %s: %s", target, exc)
        if fail_on_error:
            raise RuntimeError("Unable to read Luminary config file") from exc
        return None

    applied = 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            logger.warning(
                "Ignoring malformed Luminary config line %d in %s", number, target
            )
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if (
            not _CONFIG_KEY.fullmatch(key)
            or key == CONFIG_FILE_ENV
            or key == "LUMINARY_BRIDGE_SOURCE"
            or key.startswith("LUMINARY_INSPECTOR_")
        ):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if override or key not in environment:
            environment[key] = value
            applied += 1
    logger.debug("Loaded %d Luminary setting(s) from %s", applied, target)
    return target


# The default model has to read the language the user actually writes in. An
# English-only encoder scores a correct Indonesian question against a correct
# English memory below any usable floor, so recall abstains on memories that are
# plainly there. This multilingual model keeps English quality and adds the
# languages the user writes in.
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"

# Vector width per model. ``embedding_dim`` sizes the pgvector column, so it has
# to follow the model instead of being pinned to one model's width.
EMBEDDING_MODEL_DIMS = {
    "BAAI/bge-small-en-v1.5": 384,
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": 768,
    "intfloat/multilingual-e5-large": 1024,
}
DEFAULT_EMBEDDING_DIM = EMBEDDING_MODEL_DIMS[DEFAULT_EMBEDDING_MODEL]

# The cosine score that separates "this memory answers the question" from "this
# memory is merely topically adjacent" is a property of the embedding model, not
# of the library. These floors are measured on the controlled gold fixtures
# (benchmarks/gold_micro.jsonl and gold_extended.jsonl, strict +
# evidence-required) with every candidate scored against the question as asked.
# Reproduce or extend them with ``scripts/measure-embedding-floor.py``.
#
#   BAAI/bge-small-en-v1.5  answer-bearing cases 0.6439-0.9206
#                           no-answer cases      0.5427-0.5991
#
#   paraphrase-multilingual-mpnet-base-v2
#                           answer-bearing cases 0.3697-0.8810
#                           no-answer cases      0.2178-0.4467
#
# The gap between those two bands is the only stretch where the floor can sit.
# For bge-small-en 0.635 is its midpoint: the highest confident wrong answer
# (0.5991) stays out and the lowest correct answer (0.6439) stays in.
#
# The multilingual model's bands overlap, so no floor separates them. 0.39 sits
# inside that overlap: on the micro fixture every no-answer row stays below it,
# but the extended fixture's sixteen extra background memories raise the best
# unrelated row to 0.4467, above the floor and above correct paraphrases at
# 0.4035 and 0.3697. Raising the floor far enough to exclude that row would
# drop correct answers, so this is a choice about which error to prefer, not a
# constant to tune. Re-measure with ``scripts/measure-embedding-floor.py``
# before changing it; do not read 0.39 as "rejects every no-answer case".
#
# Any model without a measured floor keeps the conservative default, so an
# unmeasured model can only abstain more, never answer more.
MEASURED_SEMANTIC_SUPPORT_FLOORS = {
    "BAAI/bge-small-en-v1.5": 0.635,
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": 0.39,
}
CONSERVATIVE_SEMANTIC_SUPPORT_FLOOR = 0.78

# The abstention gate is the second half of the same calibration. A candidate is
# dropped below ``abstention_min_confidence``, and that number is only meaningful
# against the score distribution of one model: the score is
# ``0.75*support**2 + 0.10*strategy + 0.15*confidence``, so a model whose supports
# sit lower needs a lower gate or every correct answer is thrown away.
#
# Each value is the score of the weakest answer-bearing case on the gold
# fixtures, rounded down, so the gate never rejects a case the floor accepts.
# The gate still has to stay above a strategy-only candidate (no semantic
# support, ``0.10*0.3 + 0.15*0.9 = 0.165``), which is what keeps an off-topic
# keyword hit from answering.
MEASURED_ABSTENTION_CONFIDENCE = {
    "BAAI/bge-small-en-v1.5": 0.34,
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": 0.27,
}
DEFAULT_ABSTENTION_CONFIDENCE = 0.34


def abstention_confidence_floor(model_name: str | None) -> float:
    """Return the abstention gate measured for ``model_name``."""
    return MEASURED_ABSTENTION_CONFIDENCE.get(
        str(model_name or ""), DEFAULT_ABSTENTION_CONFIDENCE
    )

# How much a stored memory is grounded in evidence the user actually produced.
# Recall scores a candidate as ``0.75*support**2 + 0.10*strategy + 0.15*confidence``
# and abstains below ``abstention_min_confidence`` (0.34 by default), so a
# verified memory stored at 0.0 could only be recalled when the embedding score
# alone cleared the gate. That made every tool-saved memory effectively
# unreachable. The values below keep the ordering (operator > verbatim user
# quote > machine-selected claim) without zeroing the grounding signal.
EVIDENCE_CONFIDENCE = {
    "operator": 1.0,
    "user": 0.9,
    "curated_user": 0.8,
}


def semantic_support_floor(model_name: str | None) -> float:
    """Return the semantic-evidence floor measured for ``model_name``."""
    return MEASURED_SEMANTIC_SUPPORT_FLOORS.get(
        str(model_name or ""), CONSERVATIVE_SEMANTIC_SUPPORT_FLOOR
    )


@dataclass
class Settings:
    """Runtime settings for luminary-memory.

    Every field can be overridden via a ``LUMINARY_*`` environment variable
    (e.g. ``LUMINARY_BACKEND``, ``LUMINARY_DB_PATH``, ``LUMINARY_PG_DSN``),
    which makes the library deployment-friendly without code changes.

    Native agent integrations and the CLI additionally load
    ``~/.luminary/luminary.env`` through :func:`load_config_file` before
    constructing this object. Direct library callers keep the plain
    environment-only behaviour unless they call the loader themselves.
    """

    backend: str = field(default_factory=lambda: _settings_env().get("LUMINARY_BACKEND", "sqlite"))  # "sqlite" | "pgvector"
    db_path: str = field(default_factory=lambda: _settings_env().get("LUMINARY_DB_PATH", "luminary_memory.db"))
    # pgvector (only used when backend == "pgvector")
    pg_dsn: str = field(default_factory=lambda: _settings_env().get("LUMINARY_PG_DSN", "postgresql://localhost/luminary_memory"))
    # embeddings
    embedding_model: str = field(default_factory=lambda: _settings_env().get("LUMINARY_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL))
    embedding_dim: int = field(
        default_factory=lambda: _env_int(
            "LUMINARY_EMBEDDING_DIM",
            EMBEDDING_MODEL_DIMS.get(
                _settings_env().get("LUMINARY_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL),
                DEFAULT_EMBEDDING_DIM,
            ),
        )
    )
    # Stable model cache. Empty keeps fastembed's platform default, which is a
    # temp directory on Linux and Windows, so the weights are re-downloaded
    # after every reboot. Default to a persistent per-user directory instead.
    model_cache_dir: str = field(
        default_factory=lambda: _settings_env().get("LUMINARY_MODEL_CACHE", "")
        or str(Path.home() / ".luminary" / "models")
    )
    # ingest
    ingest_whitelist: list[str] = field(default_factory=lambda: _env_list("LUMINARY_INGEST_WHITELIST"))
    ingest_llm: bool = field(default_factory=lambda: _env_bool("LUMINARY_INGEST_LLM", False))
    # recall fusion
    rrf_k: int = field(default_factory=lambda: _env_int("LUMINARY_RRF_K", 60))
    dedup_jaccard_threshold: float = field(default_factory=lambda: _env_float("LUMINARY_DEDUP_JACCARD_THRESHOLD", 0.85))
    recall_cliff_threshold: float = field(default_factory=lambda: _env_float("LUMINARY_RECALL_CLIFF_THRESHOLD", 0.45))
    recall_min_score: float = field(default_factory=lambda: _env_float("LUMINARY_RECALL_MIN_SCORE", 0.0))
    importance_recall_boost: float = field(default_factory=lambda: _env_float("LUMINARY_IMPORTANCE_RECALL_BOOST", 1.0))
    strategy_weights: dict[str, float] = field(
        default_factory=lambda: {
            "semantic": _env_float("LUMINARY_WEIGHT_SEMANTIC", 0.4),
            "keyword": _env_float("LUMINARY_WEIGHT_KEYWORD", 0.3),
            "graph": _env_float("LUMINARY_WEIGHT_GRAPH", 0.2),
            "temporal": _env_float("LUMINARY_WEIGHT_TEMPORAL", 0.1),
        }
    )
    token_budget: int = field(default_factory=lambda: _env_int("LUMINARY_TOKEN_BUDGET", 4096))
    # 0 (the default) means no cap. A positive number is a hard cap that a lifecycle pass enforces.
    max_memories: int | None = field(default_factory=lambda: _env_int("LUMINARY_MAX_MEMORIES", 0))
    # Append-only ledger retention. 0 disables pruning for that ledger.
    episode_max_rows: int = field(default_factory=lambda: _env_int("LUMINARY_EPISODE_MAX_ROWS", 10000))
    event_max_rows: int = field(default_factory=lambda: _env_int("LUMINARY_EVENT_MAX_ROWS", 50000))
    evidence_max_rows: int = field(default_factory=lambda: _env_int("LUMINARY_EVIDENCE_MAX_ROWS", 50000))
    # Safety policy. Conservative by default: an unsupported answer is worse
    # than an abstention, and evidence gates every returned fact. Callers that
    # deliberately want permissive recall opt in explicitly.
    strict_recall: bool = field(default_factory=lambda: _env_bool("LUMINARY_STRICT_RECALL", True))
    scope_include_global: bool = field(
        default_factory=lambda: _env_bool("LUMINARY_SCOPE_INCLUDE_GLOBAL", False)
    )
    # "isolated" or "user" fixes the scope mode for clients built from these settings, whatever the
    # process environment says. None follows LUMINARY_SCOPE_MODE, as the CLI and native bridges do.
    scope_mode: str | None = None
    abstention_min_confidence: float = field(
        default_factory=lambda: _env_float(
            "LUMINARY_ABSTENTION_MIN_CONFIDENCE",
            abstention_confidence_floor(
                _settings_env().get("LUMINARY_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
            ),
        )
    )
    abstention_min_margin: float = field(
        default_factory=lambda: _env_float("LUMINARY_ABSTENTION_MIN_MARGIN", 0.04)
    )
    evidence_required: bool = field(
        default_factory=lambda: _env_bool("LUMINARY_EVIDENCE_REQUIRED", True)
    )
    # core memory (DB-backed, auto-loaded into the system prompt every session)
    core_tag: str = field(default_factory=lambda: _settings_env().get("LUMINARY_CORE_TAG", "core"))
    core_top_n: int = field(default_factory=lambda: _env_int("LUMINARY_CORE_TOP_N", 12))
    core_budget: int = field(default_factory=lambda: _env_int("LUMINARY_CORE_BUDGET", 8000))
    # lifecycle
    ttl_default_seconds: int | None = field(default_factory=lambda: _env_int("LUMINARY_TTL_DEFAULT_SECONDS", 0) or None)
    retention_interval_seconds: int = field(default_factory=lambda: _env_int("LUMINARY_RETENTION_INTERVAL_SECONDS", 3600))
    prune_min_importance: float = field(default_factory=lambda: _env_float("LUMINARY_PRUNE_MIN_IMPORTANCE", 0.2))
    consolidate_jaccard_threshold: float = field(default_factory=lambda: _env_float("LUMINARY_CONSOLIDATE_JACCARD_THRESHOLD", 0.9))
    consolidate_semantic: bool = field(default_factory=lambda: _env_bool("LUMINARY_CONSOLIDATE_SEMANTIC", True))
    importance_auto: bool = field(default_factory=lambda: _env_bool("LUMINARY_IMPORTANCE_AUTO", True))
    # LLM enrichment (provider-agnostic, stdlib HTTP)
    llm_base_url: str | None = field(default_factory=lambda: _settings_env().get("LUMINARY_LLM_BASE_URL") or None)
    llm_api_key: str | None = field(default_factory=lambda: _settings_env().get("LUMINARY_LLM_API_KEY") or None)
    llm_model: str = field(default_factory=lambda: _settings_env().get("LUMINARY_LLM_MODEL", "gpt-4o-mini"))
    llm_timeout: int = field(default_factory=lambda: _env_int("LUMINARY_LLM_TIMEOUT", 10))
    llm_max_tokens: int = field(default_factory=lambda: _env_int("LUMINARY_LLM_MAX_TOKENS", 512))
    # Legacy compatibility field. Memory classification is structural and no
    # longer infers durability from language-specific keyword lists.
    rule_keywords: str = field(default_factory=lambda: _settings_env().get("LUMINARY_RULE_KEYWORDS", ""))
    rule_importance: float = field(default_factory=lambda: _env_float("LUMINARY_RULE_IMPORTANCE", 0.9))
    rule_auto_replace: bool = field(default_factory=lambda: _env_bool("LUMINARY_RULE_AUTO_REPLACE", True))
    rule_auto_replace_threshold: float = field(default_factory=lambda: _env_float("LUMINARY_RULE_AUTO_REPLACE_THRESHOLD", 0.85))
    # query planner
    query_planner: bool = field(default_factory=lambda: _env_bool("LUMINARY_QUERY_PLANNER", True))
    query_planner_keyword_threshold: float = field(
        default_factory=lambda: _env_float("LUMINARY_QUERY_PLANNER_KEYWORD_THRESHOLD", 0.9)
    )
    # pgvector HNSW
    pg_hnsw_index: bool = field(default_factory=lambda: _env_bool("LUMINARY_PG_HNSW_INDEX", False))
    pg_hnsw_m: int = field(default_factory=lambda: _env_int("LUMINARY_PG_HNSW_M", 16))
    pg_hnsw_ef_construction: int = field(default_factory=lambda: _env_int("LUMINARY_PG_HNSW_EF_CONSTRUCTION", 64))

    @classmethod
    def from_environment(cls, environment: Mapping[str, str], **overrides: Any) -> Settings:
        """Build settings from one isolated environment without changing process state."""
        token = _settings_environment.set(environment)
        try:
            return cls(**overrides)
        finally:
            _settings_environment.reset(token)

    def as_dict(self) -> dict[str, Any]:
        """Return settings as a plain dict (useful for CLI `show` and config dumps)."""
        return {
            "backend": self.backend,
            "db_path": self.db_path,
            "pg_dsn": self.pg_dsn,
            "embedding_model": self.embedding_model,
            "embedding_dim": self.embedding_dim,
            "model_cache_dir": self.model_cache_dir,
            "ingest_whitelist": self.ingest_whitelist,
            "ingest_llm": self.ingest_llm,
            "rrf_k": self.rrf_k,
            "dedup_jaccard_threshold": self.dedup_jaccard_threshold,
            "recall_min_score": self.recall_min_score,
            "token_budget": self.token_budget,
            "max_memories": self.max_memories,
            "episode_max_rows": self.episode_max_rows,
            "event_max_rows": self.event_max_rows,
            "evidence_max_rows": self.evidence_max_rows,
            "strict_recall": self.strict_recall,
            "scope_include_global": self.scope_include_global,
            "scope_mode": self.scope_mode,
            "abstention_min_confidence": self.abstention_min_confidence,
            "abstention_min_margin": self.abstention_min_margin,
            "evidence_required": self.evidence_required,
            "core_tag": self.core_tag,
            "core_top_n": self.core_top_n,
            "core_budget": self.core_budget,
            "ttl_default_seconds": self.ttl_default_seconds,
            "retention_interval_seconds": self.retention_interval_seconds,
            "prune_min_importance": self.prune_min_importance,
            "consolidate_jaccard_threshold": self.consolidate_jaccard_threshold,
            "consolidate_semantic": self.consolidate_semantic,
            "importance_auto": self.importance_auto,
            "llm_base_url": self.llm_base_url,
            "llm_api_key": self.llm_api_key,
            "llm_model": self.llm_model,
            "llm_timeout": self.llm_timeout,
            "llm_max_tokens": self.llm_max_tokens,
            "rule_keywords": self.rule_keywords,
            "rule_importance": self.rule_importance,
            "rule_auto_replace": self.rule_auto_replace,
            "rule_auto_replace_threshold": self.rule_auto_replace_threshold,
            "query_planner": self.query_planner,
            "query_planner_keyword_threshold": self.query_planner_keyword_threshold,
            "pg_hnsw_index": self.pg_hnsw_index,
            "pg_hnsw_m": self.pg_hnsw_m,
            "pg_hnsw_ef_construction": self.pg_hnsw_ef_construction,
        }
