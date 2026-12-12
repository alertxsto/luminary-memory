from __future__ import annotations

import hashlib
import logging
import math
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from luminary_memory.backends import get_backend
from luminary_memory.backends.inspector import atomic_client
from luminary_memory.budget import truncate
from luminary_memory.config import (
    DEFAULT_ABSTENTION_CONFIDENCE,
    EVIDENCE_CONFIDENCE,
    Settings,
    semantic_support_floor,
)
from luminary_memory.embeddings.fastembed import FastembedEngine
from luminary_memory.ingest.llm import LLMEnricher, NoopEnricher
from luminary_memory.ingest.whitelist import WhitelistFilter
from luminary_memory.lifecycle.validity import is_current
from luminary_memory.scope import memory_matches_scope, normalize_scope
from luminary_memory.types import Memory, RecallResult

logger = logging.getLogger(__name__)

_VALID_MEMORY_STATUSES = frozenset(
    {"candidate", "active", "conflicted", "superseded", "expired", "deleted"}
)

# Function words carry no evidence that a memory answers a question. Lexical
# coverage is measured over the remaining content words so that "the" and "is"
# cannot make an off-topic row look like an answer.
_QUERY_STOPWORDS = frozenset(
    {
        "a", "about", "an", "and", "any", "are", "as", "at", "be", "been", "but",
        "by", "can", "could", "did", "do", "does", "for", "from", "had", "has",
        "have", "he", "her", "his", "how", "i", "if", "in", "into", "is", "it",
        "its", "me", "my", "no", "not", "of", "on", "or", "our", "she", "should",
        "so", "than", "that", "the", "their", "them", "then", "there", "these",
        "they", "this", "those", "to", "was", "we", "were", "what", "when",
        "where", "which", "who", "why", "will", "with", "would", "you", "your",
    }
)


def _content_hash(content: str) -> str:
    normalized = " ".join((content or "").strip().split()).casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _snapshot(memory: Memory | None) -> dict | None:
    if memory is None:
        return None
    return {
        "id": memory.id,
        "content": memory.content,
        "metadata": memory.metadata,
        "source": memory.source,
        "tags": memory.tags,
        "importance": memory.importance,
        "user_id": memory.user_id,
        "session_id": memory.session_id,
        "workspace_id": memory.workspace_id,
        "agent_id": memory.agent_id,
        "observed_at": memory.observed_at,
        "valid_from": memory.valid_from,
        "valid_to": memory.valid_to,
        "status": memory.status,
        "confidence": memory.confidence,
        "evidence_quote": memory.evidence_quote,
        "source_id": memory.source_id,
        "claim_key": memory.claim_key,
        "supersedes_id": memory.supersedes_id,
        "content_hash": memory.content_hash,
        "revision": memory.revision,
    }


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


_DIMENSION_MISMATCH_WARNED = False


def _warn_dimension_mismatch(stored: int, current: int) -> None:
    """Tell the operator once that stored vectors predate the current model."""
    global _DIMENSION_MISMATCH_WARNED
    if _DIMENSION_MISMATCH_WARNED:
        return
    _DIMENSION_MISMATCH_WARNED = True
    logger.warning(
        "stored embeddings are %d-dimensional but the configured model produces %d; "
        "those rows cannot match until you run `luminary-memory reindex`",
        stored,
        current,
    )


def _has_usable_embedding(memory: Memory) -> bool:
    """True when the row carries a real vector, not a test-double constant."""
    embedding = memory.embedding or []
    return len(embedding) >= 16 and len(
        {round(float(value), 7) for value in embedding[:16]}
    ) > 1


def _clean_embedding(value) -> list[float] | None:
    """Reject malformed vectors before they poison a backend/index."""
    if value is None:
        return None
    try:
        vector = [float(item) for item in value]
    except (TypeError, ValueError):
        return None
    if not vector or not all(math.isfinite(item) for item in vector):
        return None
    return vector


def _clean_unit_score(value, default: float = 0.5) -> float:
    """Normalize a score that is contractually bounded to ``[0, 1]``.

    Importance and confidence are persisted for a long time and can also be
    supplied by an external enricher. Treat malformed/non-finite values as a
    safe default and clamp out-of-range values before they affect ranking,
    pinning, pruning, or abstention.
    """
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed):
        return default
    return max(0.0, min(1.0, parsed))


def _clean_ttl(value) -> int | None:
    """Normalize a persisted TTL so malformed input cannot poison cleanup."""
    if value is None or value == "":
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _clean_tags(value) -> list[str]:
    """Normalize tag containers without turning a malformed string into chars."""
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, (list, tuple, set)):
        values = value
    else:
        return []
    tags: list[str] = []
    for item in values:
        tag = str(item).strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _clean_claims(value, source_text: str, content: str) -> list[dict]:
    """Validate structured claims supplied by an upstream curator.

    Curated provider paths may already have paid the enrichment cost and pass
    their validated claims through ``metadata`` with ``enrich=False``.  Treat
    those claims exactly like claims returned by the built-in enricher instead
    of silently dropping the lifecycle/provenance information.
    """
    if not isinstance(value, list):
        return []
    claims: list[dict] = []
    for claim in value:
        if not isinstance(claim, Mapping):
            continue
        subject = str(claim.get("subject") or "").strip()
        predicate = str(claim.get("predicate") or "").strip()
        obj = str(claim.get("object") or "").strip()
        quote = str(claim.get("evidence_quote") or "").strip()
        polarity = str(claim.get("polarity") or "positive").strip().lower()
        if not subject or not predicate or not obj or not quote:
            continue
        if quote not in source_text and quote not in content:
            continue
        if polarity not in {"positive", "negative", "unknown"}:
            continue
        claims.append(
            {
                "subject": subject,
                "predicate": predicate,
                "object": obj,
                "polarity": polarity,
                "confidence": _clean_unit_score(claim.get("confidence"), default=1.0),
                "evidence_quote": quote,
                "observed_at": claim.get("observed_at"),
                "valid_from": claim.get("valid_from"),
                "valid_to": claim.get("valid_to"),
            }
        )
    return claims


def _embed_safely(engine, text: str) -> list[float] | None:
    """Return a valid vector when the embedder works; keep keyword recall alive otherwise."""
    try:
        return _clean_embedding(engine.embed(text))
    except Exception:
        logger.warning("embedding failed for memory (stored without vector)", exc_info=True)
        return None


def _try_index_graph(backend, memory: Memory) -> None:
    from luminary_memory.recall.graph import index_memory_entities

    try:
        index_memory_entities(backend, memory)
        if getattr(memory, "needs_reindex", False):
            memory.needs_reindex = False
            backend.update(memory)
    except Exception:
        if backend.in_transaction:
            raise
        logger.warning("graph indexing failed for memory %s (non-fatal)", memory.id)
        try:
            memory.needs_reindex = True
            backend.update(memory)
        except Exception:
            logger.debug("could not mark memory %s for graph reindex", memory.id, exc_info=True)

if TYPE_CHECKING:
    from luminary_memory.backends.base import MemoryBackend


_WIDEN_LIMIT = 2000

class MemoryClient:
    def __init__(
        self,
        settings: Settings | None = None,
        db_path: str | None = None,
        ingest_whitelist: list[str] | None = None,
        enricher: LLMEnricher | None = None,
        engine: FastembedEngine | None = None,
        backend: MemoryBackend | None = None,
        scope: dict | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        workspace_id: str | None = None,
        agent_id: str | None = None,
    ):
        self.settings = settings or Settings()
        if db_path is not None:
            self.settings.db_path = db_path
        if ingest_whitelist is not None:
            self.settings.ingest_whitelist = ingest_whitelist

        self.backend = backend or get_backend(self.settings)
        self.whitelist = WhitelistFilter(self.settings.ingest_whitelist)
        self.engine = engine or FastembedEngine(
            model_name=self.settings.embedding_model, cache_dir=self.settings.model_cache_dir,
        )
        requested_scope = dict(scope or {})
        requested_scope.update(
            {
                key: value
                for key, value in {
                    "user_id": user_id,
                    "session_id": session_id,
                    "workspace_id": workspace_id,
                    "agent_id": agent_id,
                }.items()
                if value is not None
            }
        )
        self.scope = normalize_scope(requested_scope, mode=self.settings.scope_mode)
        # Never leave enricher None: ingest() calls .enrich() unconditionally.
        # Without a custom enricher, fall back to NoopEnricher (safe passthrough).
        self.enricher = enricher or NoopEnricher()

    def _scope_for(self, requested: Mapping | None = None) -> dict[str, str]:
        """Merge a request scope without allowing a bound scope override.

        A client constructed for one identity is a capability boundary.  It
        may refine that identity (for example by adding a session), but it
        must never be able to switch users/workspaces by passing a different
        value to an individual operation.
        """
        requested_scope = normalize_scope(requested, mode=self.settings.scope_mode)
        for field, bound_value in self.scope.items():
            requested_value = requested_scope.get(field)
            if requested_value is not None and requested_value != bound_value:
                raise PermissionError(
                    f"requested {field} does not match the client's bound scope"
                )
        # Normalized again, not copied: a plain dict would be read back under the process mode.
        return normalize_scope({**self.scope, **requested_scope}, mode=self.settings.scope_mode)

    def _assert_mutable(self, memory: Memory) -> None:
        """Require exact ownership for mutations made by a bound client.

        The scope_include_global read-compatibility switch must not turn a
        visible global row into a row that a tenant can rewrite, retract, or
        delete.
        """
        if not memory_matches_scope(
            memory,
            self.scope,
            include_global=False,
            active_only=False,
        ):
            raise PermissionError("memory is outside the client's mutable scope")

    def _is_mutable_scope(self, memory: Memory) -> bool:
        """Return whether a row may receive access/lifecycle mutations.

        Scoped clients may read compatibility-visible global rows, but even a
        read-side access bump is a mutation. Keeping this predicate separate
        from the read visibility predicate prevents recall from changing a
        shared row's access count or importance on behalf of one tenant.
        """
        return memory_matches_scope(
            memory,
            self.scope,
            include_global=False,
            active_only=False,
        )

    def _effective_scope(self, **values) -> dict[str, str]:
        return self._scope_for(values)

    def _record_event(
        self,
        event_type: str,
        memory_id: int | None,
        before: Memory | None = None,
        after: Memory | None = None,
        actor: str | None = "memory-client",
    ) -> None:
        try:
            self.backend.record_event(
                event_type,
                memory_id,
                before=_snapshot(before),
                after=_snapshot(after),
                actor=actor,
            )
        except Exception:
            if self.backend.in_transaction:
                raise
            logger.warning("memory event recording failed for %s", memory_id, exc_info=True)

    def _record_evidence(self, memory: Memory, extractor: str = "direct") -> None:
        quote = (memory.evidence_quote or memory.content or "").strip()
        if not quote or memory.id is None:
            return
        try:
            self.backend.add_evidence(
                memory.id,
                quote,
                source_id=memory.source_id or memory.source,
                observed_at=memory.observed_at,
                extractor=extractor,
                confidence=float(
                    memory.confidence if memory.confidence is not None else 1.0
                ),
            )
        except Exception:
            if self.backend.in_transaction:
                raise
            logger.warning("evidence recording failed for %s", memory.id, exc_info=True)

    def _sync_claim_status(
        self,
        memory_id: int | None,
        status: str,
        valid_to: str | None = None,
    ) -> None:
        if memory_id is None:
            return
        sync = getattr(self.backend, "sync_claim_status", None)
        if not callable(sync):
            return
        try:
            sync(memory_id, status, valid_to=valid_to)
        except Exception:
            if self.backend.in_transaction:
                raise
            logger.warning("claim status sync failed for %s", memory_id, exc_info=True)

    def _record_episode_and_claims(
        self,
        memory: Memory,
        source_text: str,
        claims: list[dict] | None = None,
        episode_id: str | None = None,
    ) -> None:
        """Persist immutable source context plus validated atomic claims."""
        if memory.id is None:
            return
        episode_id = episode_id or f"memory:{memory.id}"
        try:
            self.backend.record_episode(
                episode_id,
                source_text,
                source=memory.source,
                metadata=memory.metadata,
                user_id=memory.user_id,
                session_id=memory.session_id,
                workspace_id=memory.workspace_id,
                agent_id=memory.agent_id,
                observed_at=memory.observed_at,
            )
        except Exception:
            if self.backend.in_transaction:
                raise
            logger.warning("episode ledger write failed for %s", memory.id, exc_info=True)
            return

        # Claims are independent ledger rows. One malformed/external claim
        # must not prevent later valid claims from being retained.
        for claim in claims or []:
            try:
                claim_row = dict(claim)
                claim_row["source_episode_id"] = episode_id
                claim_row.setdefault("observed_at", memory.observed_at)
                claim_row.setdefault("valid_from", memory.valid_from)
                claim_row.setdefault("status", memory.status)
                self.backend.add_claim(
                    memory.id,
                    claim_row,
                    user_id=memory.user_id,
                    session_id=memory.session_id,
                    workspace_id=memory.workspace_id,
                    agent_id=memory.agent_id,
                )
            except Exception:
                if self.backend.in_transaction:
                    raise
                logger.warning(
                    "claim ledger write failed for %s; continuing with later claims",
                    memory.id,
                    exc_info=True,
                )

    def _find_exact_duplicate(self, content_hash: str, scope: dict[str, str]) -> Memory | None:
        finder = getattr(self.backend, "find_by_hash", None)
        if callable(finder):
            try:
                found = finder(content_hash, scope=scope)
                if found is not None and memory_matches_scope(
                    found, scope, include_global=False, active_only=True
                ):
                    return found
            except Exception:
                if self.backend.in_transaction:
                    raise
                logger.debug("backend hash lookup failed", exc_info=True)
        for existing in self.backend.all():
            existing_hash = existing.content_hash or _content_hash(existing.content)
            if existing_hash == content_hash and memory_matches_scope(
                existing, scope, include_global=False, active_only=True
            ):
                return existing
        return None

    @atomic_client
    def ingest(self,
    text: str,
    tags: list[str] | None = None,
    source: str | None = None,
    metadata: dict | None = None,
    enrich: bool = True,
    importance: float | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
    workspace_id: str | None = None,
    agent_id: str | None = None,
    observed_at: str | None = None,
    valid_from: str | None = None,
    valid_to: str | None = None,
    status: str = "active",
    confidence: float | None = None,
    evidence_quote: str | None = None,
    source_id: str | None = None,
    claim_key: str | None = None,
    supersedes_id: int | None = None,
    source_text: str | None = None,
    preserve_lineage: bool = False,) -> int | None:
        text = str(text or "").strip()
        if not text:
            return None
        if not self.whitelist.accepts(text):
            return None
        claim_source = str(source_text or text)

        content, summary, entities, extra_tags = text, None, [], []
        importance_hint: float | None = importance
        enriched_claims: list[dict] = []
        raw_claims = None
        if enrich and self.enricher is not None:
            enriched = self.enricher.enrich(text)
            if not bool(getattr(enriched, "worth_saving", True)):
                return None
            content, summary, entities, extra_tags = (
                enriched.content, enriched.summary, enriched.entities, enriched.tags,
            )
            raw_claims = getattr(enriched, "claims", []) or []
            if importance_hint is None:
                importance_hint = getattr(enriched, "importance", None)

        meta: dict = dict(metadata or {})
        if summary:
            meta["summary"] = summary
        if entities:
            meta["entities"] = entities
        claim_input = raw_claims if enrich else meta.get("claims")
        enriched_claims = _clean_claims(
            claim_input,
            claim_source,
            str(content or text),
        )
        if enriched_claims:
            meta["claims"] = enriched_claims
        elif claim_input is not None:
            # Do not retain an unvalidated claim payload in metadata when its
            # structured ledger entry was rejected by the evidence gate.
            meta.pop("claims", None)

        effective_scope = self._effective_scope(
            user_id=user_id,
            session_id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
        )
        now = _utc_now()
        observed = observed_at or meta.get("observed_at") or now
        quote = evidence_quote if evidence_quote is not None else meta.get("evidence_quote")
        if quote is None:
            quote = content
        # An extractor-provided quote is evidence only when it is grounded in
        # the original source.  Invalid quotes are discarded rather than
        # presented as provenance.
        if quote and quote not in claim_source and quote not in content:
            quote = content
        source_identifier = source_id or meta.get("source_id") or source
        canonical_claim_key = claim_key or meta.get("claim_key")
        if enriched_claims:
            first_claim = enriched_claims[0]
            if canonical_claim_key is None:
                canonical_claim_key = "|".join(
                    str(first_claim.get(field) or "").strip().casefold()
                    for field in ("subject", "predicate", "polarity")
                )
            if evidence_quote is None and first_claim.get("evidence_quote"):
                quote = str(first_claim["evidence_quote"])
            if confidence is None and first_claim.get("confidence") is not None:
                confidence = first_claim.get("confidence")
            valid_from = valid_from or first_claim.get("valid_from")
            valid_to = valid_to or first_claim.get("valid_to")
        content = str(content or "").strip()
        if not content:
            return None
        if quote and quote not in claim_source and quote not in content:
            quote = content
        confidence_value = _clean_unit_score(
            confidence if confidence is not None else meta.get("confidence", 1.0),
            default=1.0,
        )
        normalized_status = str(status or "active").lower()
        if normalized_status not in _VALID_MEMORY_STATUSES:
            raise ValueError(f"invalid memory status: {status!r}")
        base_tags = _clean_tags(tags)
        enriched_tags = _clean_tags(extra_tags)

        m = Memory(
            content=content,
            metadata=meta,
            source=source,
            tags=base_tags + [tag for tag in enriched_tags if tag not in base_tags],
            ttl_seconds=_clean_ttl(self.settings.ttl_default_seconds),
            embedding=_embed_safely(self.engine, content),
            user_id=effective_scope.get("user_id"),
            session_id=effective_scope.get("session_id"),
            workspace_id=effective_scope.get("workspace_id"),
            agent_id=effective_scope.get("agent_id"),
            observed_at=observed,
            valid_from=valid_from or meta.get("valid_from"),
            valid_to=valid_to or meta.get("valid_to"),
            status=normalized_status,
            confidence=confidence_value,
            evidence_quote=quote,
            source_id=source_identifier,
            claim_key=canonical_claim_key,
            supersedes_id=supersedes_id,
            content_hash=_content_hash(content),
        )
        if importance_hint is not None:
            # A caller-provided structured hint is explicit authority; it
            # overrides auto-estimation for this observation.
            m.importance = _clean_unit_score(importance_hint)
        elif self.settings.importance_auto:
            from luminary_memory.lifecycle.importance import estimate_importance

            m.importance = estimate_importance(m)

        # Exact duplicates are suppressed before any semantic replacement.
        # This is scope-aware and leaves an audit event so health diagnostics
        # can still report repeated write attempts.
        duplicate = self._find_exact_duplicate(m.content_hash, effective_scope)
        if duplicate is not None:
            self._record_event("duplicate_suppressed", duplicate.id, before=duplicate, after=m)
            return duplicate.id

        # Explicit claim keys enable safe versioning.  A new value without an
        # explicit supersession is retained as a conflict instead of erasing
        # the prior claim.
        if canonical_claim_key:
            # An explicit successor may be observed in another session. Preserve
            # any session capability bound on the client, but do not mistake the
            # new observation's session metadata for the predecessor's ownership.
            claim_scope = effective_scope
            if supersedes_id is not None and "session_id" not in self.scope:
                claim_scope = {key: value for key, value in effective_scope.items() if key != "session_id"}
            finder = getattr(self.backend, "find_by_claim_key", None)
            existing_claims = []
            if callable(finder):
                try:
                    existing_claims = finder(canonical_claim_key, scope=claim_scope)
                except Exception:
                    if self.backend.in_transaction:
                        raise
                    existing_claims = []
            for existing in existing_claims:
                if not memory_matches_scope(
                    existing, claim_scope, include_global=False, active_only=False
                ):
                    continue
                if existing.status not in {"active", "conflicted"}:
                    continue
                if supersedes_id is not None and existing.id == supersedes_id:
                    existing_before = self.backend.get(existing.id)
                    existing.status = "superseded"
                    existing.valid_to = existing.valid_to or now
                    self.backend.update(existing)
                    self._sync_claim_status(existing.id, "superseded", existing.valid_to)
                    self._record_event("supersede", existing.id, before=existing_before, after=existing)
                elif existing.content_hash != m.content_hash and supersedes_id is not None:
                    existing_before = self.backend.get(existing.id)
                    existing.status = "superseded"
                    existing.valid_to = existing.valid_to or now
                    self.backend.update(existing)
                    self._sync_claim_status(existing.id, "superseded", existing.valid_to)
                    self._record_event(
                        "supersede_chain", existing.id, before=existing_before, after=existing
                    )
                elif existing.content_hash != m.content_hash:
                    m.status = "conflicted"
                    if existing.status == "active":
                        existing_before = self.backend.get(existing.id)
                        existing.status = "conflicted"
                        self.backend.update(existing)
                        self._sync_claim_status(existing.id, "conflicted")
                        self._record_event("conflict", existing.id, before=existing_before, after=existing)

        # Similarity is only a candidate signal. Never infer permission to
        # overwrite a memory from wording, language, or importance alone:
        # contradictory observations remain inspectable unless the caller
        # explicitly supplies a supersession relationship.
        should_try_replace = self.settings.rule_auto_replace and supersedes_id is not None and not preserve_lineage
        if should_try_replace:
            replaced = self._maybe_replace_explicit(
                content,
                m,
                source_text=claim_source,
                claims=enriched_claims,
            )
            if replaced is not None:
                return replaced

        add_with_status = getattr(self.backend, "add_with_status", None)
        if callable(add_with_status):
            mid, inserted = add_with_status(m)
        else:  # pragma: no cover - compatibility for third-party backends
            mid, inserted = self.backend.add(m), True
        if not inserted:
            existing = self.backend.get(mid)
            self._record_event("duplicate_suppressed", mid, before=existing, after=m)
            return mid
        m.id = mid
        self._record_episode_and_claims(m, claim_source, enriched_claims)
        self._record_event("ingest", mid, after=m)
        self._record_evidence(m, extractor="enricher" if enriched_claims else "direct")
        _try_index_graph(self.backend, m)
        return mid

    def _maybe_replace_explicit(
        self,
        content: str,
        new_memory: Memory,
        *,
        source_text: str | None = None,
        claims: list[dict] | None = None,
    ) -> int | None:
        """Apply an explicitly requested replacement to a similar memory.

        Returns the id of the replaced (updated) memory, or None when nothing
        similar exists. Similarity is only a candidate check; the caller's
        explicit ``supersedes_id`` authorizes the mutation.

        This path is deliberately scope-aware.  Embedding similarity is only
        a candidate signal; the previous row and the new row are retained in
        the append-only event log so an update cannot erase the evidence trail.
        """
        from luminary_memory.recall.dedup import cosine_similarity

        try:
            new_vec = new_memory.embedding or _embed_safely(self.engine, content)
            if not new_vec:
                return None
            best_id = None
            best_score = 0.0
            for existing in self.backend.all():
                if (
                    existing.embedding is None
                    or existing.id is None
                    or existing.status != "active"
                ):
                    continue
                if not memory_matches_scope(
                    existing,
                    {
                        key: value
                        for key, value in {
                            "user_id": new_memory.user_id,
                            "session_id": new_memory.session_id,
                            "workspace_id": new_memory.workspace_id,
                            "agent_id": new_memory.agent_id,
                        }.items()
                        if value is not None
                    },
                    include_global=False,
                ):
                    continue
                score = cosine_similarity(new_vec, existing.embedding)
                if score > best_score:
                    best_score = score
                    best_id = existing.id
            threshold = float(self.settings.rule_auto_replace_threshold)
            if best_id is not None and best_score >= threshold:
                existing = self.backend.get(best_id)
                if existing is not None:
                    before = self.backend.get(best_id)
                    existing.content = content
                    existing.importance = max(existing.importance, new_memory.importance)
                    existing.embedding = new_vec
                    existing.metadata = dict(new_memory.metadata)
                    existing.tags = list(new_memory.tags)
                    existing.source = new_memory.source
                    existing.updated_at = _utc_now()
                    existing.observed_at = new_memory.observed_at
                    existing.valid_from = new_memory.valid_from
                    existing.valid_to = new_memory.valid_to
                    existing.status = new_memory.status
                    existing.claim_key = new_memory.claim_key
                    existing.supersedes_id = new_memory.supersedes_id
                    existing.evidence_quote = new_memory.evidence_quote
                    existing.source_id = new_memory.source_id
                    existing.content_hash = new_memory.content_hash
                    existing.confidence = new_memory.confidence
                    existing.needs_reindex = False
                    self.backend.update(existing)
                    # Explicit replacement is an in-place compatibility path, but
                    # it still represents a new source observation. Preserve
                    # that observation under a stable per-version episode ID
                    # and retire any old structured claims before appending
                    # the new ones. Without this, the memory text changes
                    # while the raw lineage silently remains the old fact.
                    self._sync_claim_status(best_id, "superseded", _utc_now())
                    self._record_episode_and_claims(
                        existing,
                        source_text or content,
                        claims,
                        episode_id=f"memory:{best_id}:replace:{new_memory.content_hash}",
                    )
                    self._record_event("explicit_replace", best_id, before=before, after=existing)
                    self._record_evidence(existing, extractor="explicit-replace")
                    _try_index_graph(self.backend, existing)
                    return best_id
            return None
        except Exception:
            if self.backend.in_transaction:
                raise
            return None

    @atomic_client
    def ingest_batch(self,
    texts: list[str],
    tags: list[list[str] | None] | None = None,
    source: str | None = None,
    metadata: list[dict | None] | None = None,
    enrich: bool = True,
    importance: float | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
    workspace_id: str | None = None,
    agent_id: str | None = None,
    observed_at: str | None = None,
    valid_from: str | None = None,
    valid_to: str | None = None,
    status: str = "active",
    confidence: float | None = None,
    evidence_quote: str | None = None,
    source_id: str | None = None,
    claim_key: str | None = None,
    supersedes_id: int | None = None,) -> list[int | None]:
        """Batch ingest mirroring :meth:`ingest` per item.

        Whitelist-rejected items yield ``None`` at their index. Embeddings
        are computed in a single ``embed_batch`` call. Enrichment applies
        per item (same semantics as :meth:`ingest`).
        """
        if not texts:
            return []

        n = len(texts)
        if tags is not None and len(tags) != n:
            raise ValueError("tags length must match texts length")
        if metadata is not None and len(metadata) != n:
            raise ValueError("metadata length must match texts length")
        tag_lists: list[list[str] | None] = list(tags) if tags is not None else [None] * n
        metadata_list: list[dict | None] = list(metadata) if metadata is not None else [None] * n
        normalized_status = str(status or "active").lower()
        if normalized_status not in _VALID_MEMORY_STATUSES:
            raise ValueError(f"invalid memory status: {status!r}")

        # Enrich per item, track which survive whitelist.
        prepared: list[tuple[int, str, str, list[str], dict, dict]] = []
        result: list[int | None] = [None] * n
        enriched_contents: list[str] = []
        enriched_idx_map: list[int] = []  # position in enriched_contents -> orig idx

        for i, raw_text in enumerate(texts):
            raw_text = str(raw_text or "").strip()
            if not self.whitelist.accepts(raw_text):
                continue
            content, summary, entities, extra_tags = raw_text, None, [], []
            if enrich and self.enricher is not None:
                enriched = self.enricher.enrich(raw_text)
                if not bool(getattr(enriched, "worth_saving", True)):
                    continue
                content, summary, entities, extra_tags = (
                    enriched.content, enriched.summary, enriched.entities, enriched.tags,
                )
            content = str(content or "").strip()
            if not content:
                continue
            raw_metadata = metadata_list[i]
            if raw_metadata is not None and not isinstance(raw_metadata, dict):
                raise ValueError("each metadata item must be a dict or None")
            item_metadata: dict = dict(raw_metadata or {})
            if summary:
                item_metadata["summary"] = summary
            if entities:
                item_metadata["entities"] = entities
            raw_claims = (
                getattr(enriched, "claims", []) or []
                if enrich and self.enricher is not None
                else item_metadata.get("claims")
            )
            # A batch must use the same source-grounding gate as single
            # ingest. Never persist a curator claim whose quote is absent
            # from the raw item or its stored summary.
            cleaned_claims = _clean_claims(raw_claims, raw_text, content)
            if cleaned_claims:
                item_metadata["claims"] = cleaned_claims
                first_claim = cleaned_claims[0]
                if claim_key is None and not item_metadata.get("claim_key"):
                    parts = [
                        str(first_claim.get(field) or "").strip().casefold()
                        for field in ("subject", "predicate", "polarity")
                    ]
                    if all(parts):
                        item_metadata["claim_key"] = "|".join(parts)
                if (
                    confidence is None
                    and item_metadata.get("confidence") is None
                    and first_claim.get("confidence") is not None
                ):
                    item_metadata["confidence"] = first_claim.get("confidence")
                if valid_from is None and item_metadata.get("valid_from") is None:
                    item_metadata["valid_from"] = first_claim.get("valid_from")
                if valid_to is None and item_metadata.get("valid_to") is None:
                    item_metadata["valid_to"] = first_claim.get("valid_to")
                if evidence_quote is None and not item_metadata.get("evidence_quote"):
                    item_metadata["evidence_quote"] = first_claim.get("evidence_quote")
            else:
                item_metadata.pop("claims", None)
            item_quote = evidence_quote if evidence_quote is not None else item_metadata.get("evidence_quote")
            item_quote = str(raw_text if item_quote is None else item_quote)
            if item_quote not in raw_text and item_quote not in str(content or ""):
                item_quote = str(content or raw_text)
            item_metadata["evidence_quote"] = item_quote
            effective_scope = self._effective_scope(
                user_id=user_id,
                session_id=session_id,
                workspace_id=workspace_id,
                agent_id=agent_id,
            )
            base_tags = _clean_tags(tag_lists[i])
            enriched_tags = _clean_tags(extra_tags)
            merged_tags = base_tags + [tag for tag in enriched_tags if tag not in base_tags]
            # Keep the immutable raw episode separate from the enriched
            # memory content.  A summary/quote is useful for recall, but it
            # must never replace the original source lineage.
            prepared.append((i, raw_text, content, merged_tags, item_metadata, effective_scope))
            enriched_contents.append(content)
            enriched_idx_map.append(i)

        if not prepared:
            return result
        raw_sources = {item[0]: item[1] for item in prepared}

        # Single embedding pass.
        embeddings: list[list[float]]
        try:
            batch_fn = getattr(self.engine, "embed_batch", None)
            if batch_fn is not None:
                embeddings = batch_fn(enriched_contents)
            else:
                embeddings = [self.engine.embed(t) for t in enriched_contents]
        except Exception:  # noqa: BLE001 -- embedding failure falls back per-item
            embeddings = [_embed_safely(self.engine, t) for t in enriched_contents]
        if len(embeddings) != len(prepared):
            embeddings = [_embed_safely(self.engine, t) for t in enriched_contents]

        # Build memories for surviving items — reuse ingest() semantics per
        # item: importance hint + auto-estimate + rule auto-replace. Each item
        # is still covered by the single embed_batch above (emb already holds
        # the final content's embedding), so this stays batch-efficient while
        # honouring the anti-contradiction + pin contract.
        result: list[int | None]
        memories: list[Memory] = []
        mem_orig_idx: list[int] = []
        for (orig_idx, _raw_text, content, merged_tags, item_metadata, effective_scope), emb in zip(prepared, embeddings):
            importance_hint: float | None = importance
            confidence_value = _clean_unit_score(
                confidence if confidence is not None else item_metadata.get("confidence", 1.0),
                default=1.0,
            )
            m = Memory(
                content=content,
                metadata=item_metadata,
                source=source,
                tags=merged_tags,
                ttl_seconds=_clean_ttl(self.settings.ttl_default_seconds),
                embedding=_clean_embedding(emb),
                user_id=effective_scope.get("user_id"),
                session_id=effective_scope.get("session_id"),
                workspace_id=effective_scope.get("workspace_id"),
                agent_id=effective_scope.get("agent_id"),
                observed_at=observed_at or item_metadata.get("observed_at") or _utc_now(),
                valid_from=valid_from or item_metadata.get("valid_from"),
                valid_to=valid_to or item_metadata.get("valid_to"),
                status=normalized_status,
                confidence=confidence_value,
                evidence_quote=item_metadata.get("evidence_quote", content),
                source_id=source_id or item_metadata.get("source_id") or source,
                claim_key=claim_key or item_metadata.get("claim_key"),
                supersedes_id=supersedes_id,
                content_hash=_content_hash(content),
            )
            if importance_hint is not None:
                m.importance = _clean_unit_score(importance_hint)
            elif self.settings.importance_auto:
                from luminary_memory.lifecycle.importance import estimate_importance

                m.importance = estimate_importance(m)
            memories.append(m)
            mem_orig_idx.append(orig_idx)

        # Filter through the same explicit replacement guard as ingest().
        to_insert: list[Memory] = []
        to_insert_idx: list[int] = []
        for mem, orig_idx in zip(memories, mem_orig_idx):
            duplicate = self._find_exact_duplicate(mem.content_hash, {
                key: value
                for key, value in {
                    "user_id": mem.user_id,
                    "session_id": mem.session_id,
                    "workspace_id": mem.workspace_id,
                    "agent_id": mem.agent_id,
                }.items()
                if value is not None
            })
            if duplicate is not None:
                self._record_event("duplicate_suppressed", duplicate.id, before=duplicate, after=mem)
                result[orig_idx] = duplicate.id
                continue
            if mem.claim_key:
                finder = getattr(self.backend, "find_by_claim_key", None)
                mem_scope = {
                    key: value
                    for key, value in {
                        "user_id": mem.user_id,
                        "session_id": mem.session_id,
                        "workspace_id": mem.workspace_id,
                        "agent_id": mem.agent_id,
                    }.items()
                    if value is not None
                }
                try:
                    existing_claims = finder(mem.claim_key, scope=mem_scope) if finder else []
                except Exception:
                    if self.backend.in_transaction:
                        raise
                    logger.debug("batch claim lookup failed", exc_info=True)
                    existing_claims = []
                for existing in existing_claims:
                    if not memory_matches_scope(
                        existing, mem_scope, include_global=False, active_only=False
                    ):
                        continue
                    if existing.status not in {"active", "conflicted"}:
                        continue
                    if mem.supersedes_id is not None:
                        before = self.backend.get(existing.id)
                        existing.status = "superseded"
                        existing.valid_to = existing.valid_to or _utc_now()
                        self.backend.update(existing)
                        self._sync_claim_status(existing.id, "superseded", existing.valid_to)
                        self._record_event("supersede", existing.id, before=before, after=existing)
                    elif existing.content_hash != mem.content_hash:
                        mem.status = "conflicted"
                        if existing.status == "active":
                            before = self.backend.get(existing.id)
                            existing.status = "conflicted"
                            self.backend.update(existing)
                            self._sync_claim_status(existing.id, "conflicted")
                            self._record_event("conflict", existing.id, before=before, after=existing)
            content = mem.content
            should_try = self.settings.rule_auto_replace and supersedes_id is not None
            if should_try:
                replaced = self._maybe_replace_explicit(
                    content,
                    mem,
                    source_text=raw_sources[orig_idx],
                    claims=list(mem.metadata.get("claims") or []),
                )
                if replaced is not None:
                    result[orig_idx] = replaced
                    continue
            to_insert.append(mem)
            to_insert_idx.append(orig_idx)

        if to_insert:
            add_many_with_status = getattr(self.backend, "add_many_with_status", None)
            if callable(add_many_with_status):
                added = add_many_with_status(to_insert)
            else:  # pragma: no cover - compatibility for third-party backends
                added = [(mid, True) for mid in self.backend.add_many(to_insert)]
            for mem, (mid, inserted), orig_idx in zip(to_insert, added, to_insert_idx):
                mem.id = mid
                if not inserted:
                    existing = self.backend.get(mid)
                    self._record_event(
                        "duplicate_suppressed", mid, before=existing, after=mem
                    )
                    result[orig_idx] = mid
                    continue
                self._record_event("ingest", mid, after=mem)
                self._record_episode_and_claims(
                    mem,
                    raw_sources[orig_idx],
                    list(mem.metadata.get("claims") or []),
                )
                self._record_evidence(mem, extractor="batch")
                _try_index_graph(self.backend, mem)
                result[orig_idx] = mid
        return result

    def get(self, id: int, scope: dict | None = None) -> Memory | None:
        memory = self.backend.get(id)
        effective_scope = self._scope_for(scope)
        if memory is not None and not memory_matches_scope(
            memory,
            effective_scope,
            include_global=bool(getattr(self.settings, "scope_include_global", True)),
            active_only=False,
        ):
            return None
        return memory

    @atomic_client
    def supersede(self,
    memory_id: int,
    content: str,
    *,
    evidence_quote: str | None = None,
    observed_at: str | None = None,
    valid_from: str | None = None,
    valid_to: str | None = None,
    source: str | None = None,
    source_id: str | None = None,
    session_id: str | None = None,
    metadata: dict | None = None,
    tags: list[str] | None = None,
    claims: list[dict] | None = None,
    source_text: str | None = None,) -> int | None:
        """Create a new version of a claim while preserving the old row.

        ``claims`` and ``source_text`` let an evidence-grounded curator carry
        the new claim ledger forward when its quote lives in the conversation
        turn rather than in the distilled memory content.
        ``session_id`` attributes a new observation to its current session;
        when omitted, the successor retains the predecessor's session.
        """
        previous = self.get(memory_id)
        if previous is None:
            raise ValueError(f"memory {memory_id} does not exist in this scope")
        self._assert_mutable(previous)
        if not previous.claim_key:
            previous.claim_key = f"memory:{previous.id}"
            self.update(previous)
        next_metadata = dict(metadata or previous.metadata)
        if claims is not None:
            next_metadata["claims"] = claims
        return self.ingest(
            content,
            tags=list(tags if tags is not None else previous.tags),
            source=source if source is not None else previous.source,
            metadata=next_metadata,
            enrich=False,
            importance=previous.importance,
            user_id=previous.user_id,
            session_id=session_id if session_id is not None else previous.session_id,
            workspace_id=previous.workspace_id,
            agent_id=previous.agent_id,
            observed_at=observed_at,
            valid_from=valid_from,
            valid_to=valid_to,
            evidence_quote=evidence_quote or content,
            source_id=source_id or previous.source_id,
            claim_key=previous.claim_key,
            supersedes_id=memory_id,
            source_text=source_text,
            preserve_lineage=True,
        )

    @atomic_client
    def set_core(self,
    memory_id: int,
    *,
    pinned: bool = True,) -> Memory | None:
        """Promote an active memory into auto-loaded core context, or demote it.

        Core membership is one explicit tag plus the pinned importance floor; the
        same rule runs for the CLI and the owner-confirmed inspector so the two
        surfaces cannot drift.
        """
        if not isinstance(pinned, bool):
            raise TypeError("pinned must be a boolean")
        memory = self.get(memory_id)
        if memory is None:
            raise ValueError(f"memory {memory_id} does not exist in this scope")
        if memory.status != "active":
            raise ValueError(f"memory {memory_id} is {memory.status}; only an active memory can change core designation")
        tag = str(getattr(self.settings, "core_tag", "core") or "core")
        floor = float(getattr(self.settings, "rule_importance", 0.9) or 0.9)
        floor = max(0.0, min(1.0, floor))
        memory.tags = [existing for existing in (memory.tags or []) if existing != tag]
        if pinned:
            memory.tags.append(tag)
            memory.importance = max(float(memory.importance or 0.0), floor)
        else:
            memory.importance = min(float(memory.importance or 0.0), max(0.0, floor - 0.01))
        self.update(memory)
        return self.get(memory_id)

    @atomic_client
    def resolve_conflict(self,
    memory_id: int,
    *,
    status: str = "active",
    evidence_quote: str | None = None,
    source_id: str | None = None,) -> None:
        """Explicitly resolve a conflicted claim; never silently merge it."""
        if status not in {"active", "conflicted", "superseded", "expired"}:
            raise ValueError("invalid conflict resolution status")
        memory = self.get(memory_id)
        if memory is None:
            raise ValueError(f"memory {memory_id} does not exist in this scope")
        before = self.backend.get(memory_id)
        memory.status = status
        if evidence_quote:
            memory.evidence_quote = evidence_quote
        if source_id:
            memory.source_id = source_id
        self.update(memory)
        self._sync_claim_status(memory_id, status)
        self._record_event("resolve_conflict", memory_id, before=before, after=memory)

    @atomic_client
    def retract(self, memory_id: int, *, reason: str | None = None) -> None:
        """Soft-delete a claim while retaining the row and audit history."""
        memory = self.get(memory_id)
        if memory is None:
            raise ValueError(f"memory {memory_id} does not exist in this scope")
        before = self.backend.get(memory_id)
        memory.status = "deleted"
        if reason:
            memory.metadata = dict(memory.metadata or {})
            memory.metadata["retraction_reason"] = reason
        self.update(memory)
        self._record_event("retract", memory_id, before=before, after=memory)

    @atomic_client
    def update(self, memory: Memory) -> None:
        """Update a memory and keep every derived index/provenance in sync."""
        if memory.id is None:
            raise ValueError("cannot update a memory without an id")
        before = self.backend.get(memory.id)
        if before is None:
            raise ValueError(f"memory {memory.id} does not exist")
        self._assert_mutable(before)
        self._assert_mutable(memory)
        changed_content = before.content != memory.content
        claim_status_after_update: str | None = None
        if changed_content:
            memory.content = str(memory.content or "").strip()
            if not memory.content:
                raise ValueError("memory content cannot be empty")
            memory.embedding = _embed_safely(self.engine, memory.content)
            memory.content_hash = _content_hash(memory.content)
            quote = str(memory.evidence_quote or "").strip()
            memory.evidence_quote = quote if quote and quote in memory.content else memory.content
            memory.needs_reindex = False
            # Updating a row in place must not leave old structured claims
            # attached to new content. Callers that need a new claim lineage
            # should use supersede(); ordinary updates retire the old claim
            # rows and clear the stale canonical key.
            claim_status_after_update = "superseded"
            if memory.claim_key == before.claim_key:
                memory.claim_key = None
                memory.metadata = dict(memory.metadata or {})
                memory.metadata.pop("claims", None)
        memory.updated_at = _utc_now()
        memory.status = memory.status or "active"
        if memory.status in {"deleted", "expired", "superseded"}:
            claim_status_after_update = memory.status
        memory.importance = _clean_unit_score(memory.importance)
        memory.confidence = _clean_unit_score(memory.confidence, default=1.0)
        # Recompute canonical persisted fields even when the caller did not
        # change content. A long-lived caller may hand us a stale/tampered
        # Memory object whose hash, score, embedding, or TTL no longer agrees
        # with its content.
        memory.content = str(memory.content or "").strip()
        if not memory.content:
            raise ValueError("memory content cannot be empty")
        memory.content_hash = _content_hash(memory.content)
        memory.metadata = dict(memory.metadata or {}) if isinstance(memory.metadata, dict) else {}
        memory.tags = _clean_tags(memory.tags)
        memory.embedding = _clean_embedding(memory.embedding)
        memory.ttl_seconds = _clean_ttl(memory.ttl_seconds)
        quote = str(memory.evidence_quote or "").strip()
        memory.evidence_quote = quote if quote and quote in memory.content else memory.content
        if memory.status not in _VALID_MEMORY_STATUSES:
            raise ValueError(f"invalid memory status: {memory.status!r}")
        self.backend.update(memory)
        # Record the mutation only after the durable row update succeeds; an
        # event must never claim a state transition that was rolled back.
        self._record_event("update", memory.id, before=before, after=memory)
        if claim_status_after_update is not None:
            self._sync_claim_status(memory.id, claim_status_after_update, _utc_now())
        self._record_evidence(memory, extractor="update")
        if changed_content or before.tags != memory.tags:
            _try_index_graph(self.backend, memory)

    @atomic_client
    def delete(self, id: int) -> None:
        """Delete a memory, recording the pre-delete snapshot first."""
        before = self.backend.get(id)
        if before is None:
            return
        self._assert_mutable(before)
        self._record_event("delete", id, before=before)
        self._sync_claim_status(id, "deleted", _utc_now())
        self.backend.delete(id)

    def list(
        self,
        limit: int = 100,
        offset: int = 0,
        scope: dict | None = None,
    ) -> list[Memory]:
        """List memories, most recent first (SQL-level pagination when supported).

        ``limit=0`` means unlimited (return all). Negative limits raise ``ValueError``.
        """
        n = int(limit)
        if n < 0:
            raise ValueError("limit must be >= 0 (0 means unlimited)")
        o = int(offset)
        if o < 0:
            raise ValueError("offset must be >= 0")
        eff_limit: int | None = None if n == 0 else n
        effective_scope = self._scope_for(scope)
        include_global = bool(self.settings.scope_include_global)
        recent = getattr(self.backend, "recent", None)
        if recent is not None:
            try:
                return recent(
                    limit=eff_limit,
                    offset=o,
                    scope=effective_scope,
                    include_global=include_global,
                )
            except TypeError:
                pass
        # fallback for backends without SQL pagination
        from luminary_memory.recall.temporal import _parse_dt

        all_mem = [
            m for m in self.backend.all()
            if memory_matches_scope(
                m,
                effective_scope,
                include_global=include_global,
            )
        ]
        all_mem.sort(key=lambda m: (_parse_dt(m.created_at or ""), -(m.id or 0)), reverse=True)
        sliced = all_mem[o:]
        return sliced if eff_limit is None else sliced[:eff_limit]

    def search(
        self,
        query: str,
        limit: int = 10,
        scope: dict | None = None,
    ) -> list[tuple[Memory, float]]:
        """Direct keyword (FTS) search without the full recall pipeline.

        ``limit=0`` means unlimited; negative limits raise ``ValueError``.
        """
        n = int(limit)
        if n < 0:
            raise ValueError("limit must be >= 0 (0 means unlimited)")
        eff = None if n == 0 else n
        if not (query or "").strip():
            return []
        # Resolve scope outside the backend fallback handlers.  A scope
        # violation is a caller error/security boundary, not an empty search
        # result and must never be swallowed as a backend failure.
        effective_scope = self._scope_for(scope)
        try:
            return self.backend.keyword_search(
                query,
                limit=eff,
                scope=effective_scope,
                include_global=bool(getattr(self.settings, "scope_include_global", True)),
            )
        except TypeError:
            try:
                include_global = bool(getattr(self.settings, "scope_include_global", True))
                needs_local_filter = bool(effective_scope) or not include_global
                fallback = self.backend.keyword_search(
                    query,
                    limit=None if needs_local_filter else eff,
                )
                filtered = [
                    row
                    for row in fallback
                    if not needs_local_filter
                    or memory_matches_scope(
                        row[0],
                        effective_scope,
                        include_global=include_global,
                    )
                ]
                return filtered if eff is None else filtered[:eff]
            except Exception:  # noqa: BLE001
                return []
        except Exception:  # noqa: BLE001
            return []

    def stats(self) -> dict:
        """Store statistics: count, oldest/newest, avg importance, tags."""
        import statistics

        all_mem = self.list(limit=0)
        n = len(all_mem)
        if not n:
            return {
                "count": 0,
                "oldest": None,
                "newest": None,
                "avg_importance": 0.0,
                "top_tags": {},
            }

        avg_importance = statistics.fmean([m.importance for m in all_mem])
        tag_counts: dict[str, int] = {}
        for m in all_mem:
            for t in m.tags or []:
                tag_counts[t] = tag_counts.get(t, 0) + 1
        top_tags = sorted(tag_counts.items(), key=lambda kv: -kv[1])[:10]
        created = sorted(m.created_at or "" for m in all_mem)
        return {
            "count": n,
            "oldest": created[0] if created else None,
            "newest": created[-1] if created else None,
            "avg_importance": round(avg_importance, 3),
            "top_tags": dict(top_tags),
        }

    def reindex_embeddings(self, batch_size: int = 32) -> dict[str, int]:
        """Re-embed every stored row with the configured model.

        Changing ``embedding_model`` changes the vector width, and recall skips
        any row whose width does not match the query vector. Without this pass a
        model change silently de-indexes the whole store: the rows are still
        there, they just never match again.

        The pass is store-wide on purpose. Vectors are a derived index, not
        content, so a migration has to cover rows outside the caller's scope or
        those rows stay invisible to their own owners.
        """
        rows = self.backend.all()
        reindexed = 0
        unchanged = 0
        failed = 0
        repaired = 0
        width = len(self.engine.embed("probe"))
        for start in range(0, len(rows), max(1, batch_size)):
            batch = rows[start : start + max(1, batch_size)]
            for memory in batch:
                content = str(memory.content or "").strip()
                if not content:
                    failed += 1
                    continue
                # Rows written before the grounding-confidence fix carry 0.0
                # even though their evidence was verified, which keeps them
                # below the abstention gate forever. Repair them in the same
                # pass so one command brings an old store up to date.
                origin = (memory.metadata or {}).get("native_evidence", {}).get("origin")
                if origin in EVIDENCE_CONFIDENCE and float(memory.confidence or 0.0) <= 0.0:
                    memory.confidence = EVIDENCE_CONFIDENCE[origin]
                    self.backend.update(memory)
                    repaired += 1
                current = _clean_embedding(memory.embedding)
                if current is not None and len(current) == width:
                    unchanged += 1
                    continue
                try:
                    vector = _clean_embedding(self.engine.embed(content))
                except Exception:
                    logger.warning(
                        "reindex failed for memory %s (vector left unchanged)",
                        memory.id,
                        exc_info=True,
                    )
                    failed += 1
                    continue
                if vector is None:
                    failed += 1
                    continue
                memory.embedding = vector
                self.backend.update(memory)
                reindexed += 1
        return {
            "total": len(rows),
            "reindexed": reindexed,
            "unchanged": unchanged,
            "failed": failed,
            "confidence_repaired": repaired,
            "dim": width,
            "model": self.settings.embedding_model,
        }

    def count(self) -> int:
        """Return active, scope-visible rows in the public client view."""
        # Client count is the active, scope-visible view and therefore stays
        # consistent with list(). Backends still expose raw row counts for
        # low-level diagnostics and migration checks.
        return len(self.list(limit=0))

    def run_lifecycle(self, semantic: bool | None = None) -> dict[str, int]:
        from luminary_memory.lifecycle.runner import run_lifecycle

        # Global rows are visible to a scoped client only for read
        # compatibility. Lifecycle is mutating, so it must never prune,
        # consolidate, or reindex those shared rows on a tenant's behalf.
        mutation_include_global = bool(
            getattr(self.settings, "scope_include_global", True)
        ) and not bool(self.scope)
        return run_lifecycle(
            self.backend,
            self.settings,
            semantic=semantic,
            scope=self.scope,
            include_global=mutation_include_global,
        )

    def _reestimate_accessed_importance(self, ids: list[int]) -> int:
        """Re-estimate importance for *ids* right after a recall access bump.

        Uses the same ``estimate_importance`` as the lifecycle so behavior is
        consistent: access_count and last_accessed_at (both just bumped by
        ``touch_memories``) raise a frequently-recalled memory's importance, so
        ``top_by_importance`` surfaces it in the next turn's query recall
        block. Pinned rules (>= pin threshold) are never downgraded. Batched —
        one read (get_many) + one write (update_importances).
        """
        from luminary_memory.lifecycle.importance import estimate_importance, is_pinned

        pin_threshold = float(getattr(self.settings, "rule_importance", 0.9) or 0.9)
        core_tag = str(getattr(self.settings, "core_tag", "core") or "core")
        get_many = getattr(self.backend, "get_many", None)
        if get_many is None:
            return 0
        by_id = get_many(ids)
        if not by_id:
            return 0
        max_access = max(
            (int(getattr(m, "access_count", 0) or 0) for m in by_id.values()),
            default=1,
        )
        changed: list[tuple[float, int]] = []
        for mid, m in by_id.items():
            if is_pinned(m, pin_threshold, core_tag):
                continue
            new_imp = estimate_importance(m, max_access=max_access)
            if abs(float(m.importance or 0) - new_imp) > 1e-6:
                changed.append((float(new_imp), int(mid)))
        if not changed:
            return 0
        bulk = getattr(self.backend, "update_importances", None)
        if bulk is not None:
            bulk(changed)
            return len(changed)
        for new_imp, mid in changed:
            m = by_id.get(mid)
            if m is not None:
                m.importance = new_imp
                self.backend.update(m)
        return len(changed)

    def health_score(self) -> dict:
        """Store health report: overall 0-100 plus per-dimension breakdown.

        Dimensions (all computed from existing store data — no new schema):

        - ``duplicate_rate`` — share of memories with a near-duplicate
          (Jaccard token overlap > dedup threshold).
        - ``staleness`` — share of recall memories that are unaccessed, old, or
          have malformed access timestamps; core-tagged memories are loaded
          through the system-prompt path rather than query recall, so their
          recall access counters are not treated as evidence of staleness.
          The dimension also reports the reason counts.
        - ``importance`` — share of memories above ``prune_min_importance``.
        - ``density`` — share of memories with graph relations.
        - ``size`` — store volume vs a healthy scale (0 = empty, 100 = full).

        Returns ``{"score": float, "dimensions": {...}, "recommendations": [...]}``.
        """
        # Health is an explicit diagnostic operation, so it must inspect the
        # full active scope. Sampling 500 rows made the report claim a false
        # store size and hide long-tail staleness in long-lived deployments.
        memories = self.list(limit=0)
        total = len(memories)
        if total == 0:
            return {
                "score": 100.0,
                "dimensions": {},
                "recommendations": ["store is empty — nothing to worry about"],
            }

        # --- duplicate_rate -------------------------------------------------
        dup_count = 0
        # Build inverted index: token -> set of memory indices. Two memories
        # whose Jaccard similarity exceeds the threshold MUST share at least
        # one token, so the candidate set is the union of co-occurring tokens.
        # This turns O(N²) into per-token-bucket comparisons, lossless.
        token_to_idx: dict[str, set[int]] = {}
        tokenized: list[set[str] | None] = []
        for i, m in enumerate(memories):
            toks = set(str(m.content).lower().split())
            if not toks:
                tokenized.append(None)
                continue
            tokenized.append(toks)
            for t in toks:
                token_to_idx.setdefault(t, set()).add(i)
        for i, m in enumerate(memories):
            a_tokens = tokenized[i]
            if not a_tokens:
                continue
            candidates: set[int] = set()
            for t in a_tokens:
                candidates.update(token_to_idx.get(t, ()))
            candidates.discard(i)
            for j in candidates:
                if j <= i:
                    continue
                b_tokens = tokenized[j]
                if not b_tokens:
                    continue
                jac = len(a_tokens & b_tokens) / len(a_tokens | b_tokens)
                if jac > self.settings.dedup_jaccard_threshold:
                    dup_count += 1
                    # The original broke per-anchor (short-circuited). We
                    # still count each anchor at most once, but now we only
                    # scan candidates instead of the full tail. Mark j so the
                    # outer loop skips spent anchors (simulates the original
                    # break-per-anchor logic).
                    break
        # Exact duplicates are now suppressed at write time.  Count the
        # suppressed attempts as pollution pressure too, otherwise the new
        # safe dedup path would make health look perfect after a duplicate
        # storm simply because only one row survived.
        try:
            from luminary_memory.recall.graph import _exec

            conn = getattr(self.backend, "conn", None)
            if conn is not None:
                scoped_ids = [m.id for m in memories if m.id is not None]
                if self.scope and not scoped_ids:
                    suppressed = 0
                elif self.scope:
                    suppressed = 0
                    # SQLite's default bind limit is commonly 999; count in
                    # chunks so a scoped long-lived store remains auditable.
                    for start in range(0, len(scoped_ids), 900):
                        chunk = scoped_ids[start : start + 900]
                        placeholders = ",".join("?" for _ in chunk)
                        suppressed += _exec(
                            self.backend,
                            "SELECT COUNT(*) FROM memory_events "
                            f"WHERE event_type = 'duplicate_suppressed' AND memory_id IN ({placeholders})",
                            chunk,
                        ).fetchone()[0]
                else:
                    suppressed = _exec(
                        self.backend,
                        "SELECT COUNT(*) FROM memory_events WHERE event_type = 'duplicate_suppressed'"
                    ).fetchone()[0]
                dup_count += min(total, int(suppressed or 0))
        except Exception:
            logger.debug("duplicate event count unavailable for backend", exc_info=True)
        dup_rate = dup_count / total
        dup_health = max(0.0, 100.0 * (1.0 - dup_rate * 5))  # 20% dupes → 0

        # --- staleness ------------------------------------------------------
        from datetime import datetime, timedelta

        cutoff = datetime.now(UTC) - timedelta(days=30)
        stale_count = 0
        never_accessed_count = 0
        not_accessed_30d_count = 0
        malformed_access_count = 0
        core_tag = str(getattr(self.settings, "core_tag", "core") or "core")
        core_tagged_count = 0
        for m in memories:
            if core_tag in (getattr(m, "tags", None) or []):
                # Core rows are surfaced by the provider's always-loaded
                # prompt path. They do not pass through recall(), so a zero
                # last_accessed_at is expected and must not look like noise.
                core_tagged_count += 1
                continue
            if not m.last_accessed_at:
                # Never-read recall memories are stale for this diagnostic;
                # treating them as fresh hides accumulating noise.
                stale_count += 1
                never_accessed_count += 1
                continue
            try:
                ts = datetime.fromisoformat(m.last_accessed_at)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=UTC)
                if ts < cutoff:
                    stale_count += 1
                    not_accessed_30d_count += 1
            except Exception:  # noqa: BLE001 -- malformed timestamps are stale
                # A malformed access timestamp cannot prove freshness.
                stale_count += 1
                malformed_access_count += 1
        recall_total = total - core_tagged_count
        stale_rate = stale_count / recall_total if recall_total else 0.0
        stale_health = max(0.0, 100.0 * (1.0 - stale_rate * 3))  # 33% stale → 0

        # --- importance -------------------------------------------------------
        imp_min = float(getattr(self.settings, "prune_min_importance", 0.2) or 0.2)
        imp_above = sum(1 for m in memories if (m.importance or 0) >= imp_min)
        imp_rate = imp_above / total
        imp_health = 100.0 * imp_rate

        # --- density ----------------------------------------------------------
        try:
            conn = getattr(self.backend, "conn", None)
            rel_count = 0
            if conn is not None:
                from luminary_memory.recall.graph import _exec
                from luminary_memory.scope import scope_sql

                scope_where, scope_params = scope_sql(
                    self.scope,
                    alias="m",
                    include_global=bool(getattr(self.settings, "scope_include_global", True)),
                )
                rel_count = _exec(
                    self.backend,
                    "SELECT COUNT(DISTINCT r.memory_id) FROM relations r "
                    f"JOIN memories m ON m.id = r.memory_id WHERE {scope_where}",
                    scope_params,
                ).fetchone()[0]
            density_rate = rel_count / total
        except Exception:  # noqa: BLE001 -- backends without graph tables
            density_rate = 0.0
        density_health = 100.0 * min(1.0, density_rate * 3)  # 33% density → 100

        # --- size --------------------------------------------------------------
        # 0 memories = 0; scale toward 100 at ~1k memories
        size_health = min(100.0, 100.0 * (total / 1000))

        dims = {
            "duplicate_rate": {"value": round(dup_rate, 4), "weight": 0.25, "health": round(dup_health, 1)},
            "staleness": {
                "value": round(stale_rate, 4),
                "weight": 0.25,
                "health": round(stale_health, 1),
                "stale_count": stale_count,
                "never_accessed_count": never_accessed_count,
                "not_accessed_30d_count": not_accessed_30d_count,
                "malformed_access_count": malformed_access_count,
                "core_tagged_count": core_tagged_count,
                "recall_memory_count": recall_total,
            },
            "importance": {"value": round(imp_rate, 4), "weight": 0.20, "health": round(imp_health, 1)},
            "density": {"value": round(density_rate, 4), "weight": 0.15, "health": round(density_health, 1)},
            "size": {"value": total, "weight": 0.15, "health": round(size_health, 1)},
        }
        score = sum(d["health"] * d["weight"] for d in dims.values())

        recs = []
        if dup_health <= 70:
            recs.append(f"duplicates detected ({dup_rate:.0%}) — run `luminary-memory lifecycle` to consolidate")
        if stale_health <= 70:
            reasons = []
            if never_accessed_count:
                reasons.append(f"{never_accessed_count} never accessed")
            if not_accessed_30d_count:
                reasons.append(f"{not_accessed_30d_count} not accessed in >30d")
            if malformed_access_count:
                reasons.append(f"{malformed_access_count} malformed access timestamps")
            detail = "; ".join(reasons)
            recs.append(
                f"{stale_count} stale or unverified memories"
                f" ({detail}) — run lifecycle prune or LLM maintenance"
            )
        if imp_health <= 70:
            recs.append("low-value memories present — review store or raise prune_min_importance")
        if density_health <= 50 and total >= 20:
            recs.append("low graph density — entities may not be indexed for richer recall")
        return {"score": round(score, 1), "dimensions": dims, "recommendations": recs}

    def _mutable_memories(self, limit: int = 0) -> list[Memory]:
        """Return active rows that this client is allowed to mutate.

        ``list()`` intentionally includes compatibility-visible global rows for
        reads. Maintenance has a different contract: it must review only exact
        ownership, otherwise a shared row can be exposed to a tenant curator or
        repeatedly rejected by the mutation guard.
        """
        n = int(limit)
        if n < 0:
            raise ValueError("limit must be >= 0")
        effective_limit: int | None = None if n == 0 else n
        recent = getattr(self.backend, "recent", None)
        if recent is not None:
            try:
                rows = recent(
                    limit=effective_limit,
                    offset=0,
                    scope=self.scope,
                    include_global=False,
                )
                return [
                    row
                    for row in rows
                    if memory_matches_scope(
                        row,
                        self.scope,
                        include_global=False,
                        active_only=True,
                    )
                ]
            except TypeError:
                pass

        from luminary_memory.recall.temporal import _parse_dt

        rows = [
            memory
            for memory in self.backend.all()
            if memory_matches_scope(
                memory,
                self.scope,
                include_global=False,
                active_only=True,
            )
        ]
        rows.sort(key=lambda m: (_parse_dt(m.created_at or ""), -(m.id or 0)), reverse=True)
        return rows if effective_limit is None else rows[:effective_limit]

    def run_maintenance(self, review_all: bool = True) -> dict:
        """Generate scoped maintenance proposals without changing memories."""
        from luminary_memory.inspector.llm_maintenance import generate

        return generate(self, review_all=review_all)

    def export(self, path, include_embeddings: bool = True) -> dict:
        """Export all memories to *path* (versioned JSON)."""
        from luminary_memory.export import export_memories

        return export_memories(
            self.backend,
            path,
            include_embeddings=include_embeddings,
            scope=self.scope,
            include_global=bool(getattr(self.settings, "scope_include_global", True)),
        )

    def import_memories(self, path) -> dict:
        """Import memories from *path* (recomputes embeddings when absent)."""
        from luminary_memory.export import import_memories

        try:
            return import_memories(
                self.backend,
                path,
                engine=self.engine,
                scope=self.scope,
                include_global=bool(getattr(self.settings, "scope_include_global", True)),
            )
        except Exception:
            logger.exception("import_memories failed for %s", path)
            raise

    def graph(self, limit: int = 20) -> dict:
        """Return the knowledge graph: top entities and their co-occurrence edges.

        Shape: ``{"entities": [{"name", "degree", "memories"}],
        "relations": [{"source", "target", "weight"}]}``. Backends without a
        queryable graph table return empty lists (pgvector falls back safely).
        """
        entities: list[dict] = []
        relations: list[dict] = []
        if getattr(self.backend, "conn", None) is None:
            return {"entities": entities, "relations": relations}
        try:
            from luminary_memory.recall.graph import _exec
            from luminary_memory.scope import scope_sql

            graph_limit = max(0, int(limit))
            scope_where, scope_params = scope_sql(
                self.scope,
                alias="m",
                include_global=bool(getattr(self.settings, "scope_include_global", True)),
                active_only=True,
            )
            rows = _exec(
                self.backend,
                "SELECT e.name, COUNT(DISTINCT r.source_id) + COUNT(DISTINCT r.target_id) AS degree, "
                "COUNT(DISTINCT r.memory_id) AS memories "
                "FROM entities e "
                "JOIN relations r ON r.source_id = e.id OR r.target_id = e.id "
                f"JOIN memories m ON m.id = r.memory_id AND {scope_where} "
                "GROUP BY e.id ORDER BY degree DESC LIMIT ?",
                (*scope_params, graph_limit),
            ).fetchall()
            for r in rows:
                entities.append({
                    "name": r[0], "degree": int(r[1] or 0), "memories": int(r[2] or 0),
                })
            rel_rows = _exec(
                self.backend,
                "SELECT s.name, t.name, MAX(r.weight) AS weight "
                "FROM relations r "
                "JOIN entities s ON s.id = r.source_id "
                "JOIN entities t ON t.id = r.target_id "
                f"JOIN memories m ON m.id = r.memory_id AND {scope_where} "
                "GROUP BY r.source_id, r.target_id "
                "ORDER BY weight DESC LIMIT ?",
                (*scope_params, graph_limit),
            ).fetchall()
            for r in rel_rows:
                relations.append({"source": r[0], "target": r[1], "weight": float(r[2] or 0.0)})
        except Exception:
            logger.exception("graph query failed (non-fatal)")
            return {"entities": [], "relations": []}
        return {"entities": entities, "relations": relations}

    def close(self) -> None:
        self.backend.close()

    def recall(
        self,
        query: str,
        limit: int = 10,
        token_budget: int | None = None,
        tags: list[str] | None = None,
        tag_mode: str = "any",
        scope: dict | None = None,
        strict: bool | None = None,
        include_conflicted: bool = False,
    ) -> RecallResult:
        query = str(query or "").strip()
        n_limit = int(limit)
        if n_limit < 0:
            raise ValueError("limit must be >= 0 (0 means unlimited)")
        output_limit: int | None = None if n_limit == 0 else n_limit
        from luminary_memory.recall.dedup import dedup_jaccard
        from luminary_memory.recall.filters import is_noise_memory
        from luminary_memory.recall.fusion import reciprocal_rank_fusion
        from luminary_memory.recall.graph import graph_recall
        from luminary_memory.recall.keyword import keyword_recall
        from luminary_memory.recall.semantic import semantic_recall
        from luminary_memory.recall.temporal import temporal_recall

        effective_scope = self._scope_for(scope)
        include_global = bool(getattr(self.settings, "scope_include_global", True))
        strict_policy = bool(
            getattr(self.settings, "strict_recall", False) if strict is None else strict
        )
        if tag_mode not in {"any", "all", "strict"}:
            raise ValueError("tag_mode must be one of: any, all, strict")
        if not query:
            return RecallResult(
                memories=[],
                scores=[],
                strategies_hit={},
                status="abstain" if strict_policy else "empty",
                reason="empty_query",
            )
        # Keep the user's query intact. Retrieval gets language-neutral signal
        # from embeddings, graph entities, keyword matches, and temporal
        # evidence; a baked-in synonym table would silently privilege one
        # vocabulary and can create false positives.
        query_for_retrieval = query

        budget = token_budget if token_budget is not None else self.settings.token_budget
        rrf_k = self.settings.rrf_k
        dedup_threshold = self.settings.dedup_jaccard_threshold
        cliff_threshold = self.settings.recall_cliff_threshold
        use_planner = bool(getattr(self.settings, "query_planner", True))
        planner_threshold = float(getattr(self.settings, "query_planner_keyword_threshold", 0.9))

        # Eligibility is decided before a strategy's top-N cutoff, so the
        # fetch is over-sampled rather than asking each strategy for exactly
        # the caller's page size.
        eff = output_limit
        enabled = None

        strategies: list[list[tuple]] = []
        # Order matters for planner temporal guard: keyword first.
        def _strategy_calls(limit: int | None) -> list[tuple[str, object]]:
            # `limit=None` means "as many as the source can supply"; the
            # bounded pass uses it only when a saturated page hid an eligible
            # candidate.
            return [
                (
                    "semantic",
                    lambda: semantic_recall(
                        self.backend,
                        self.engine,
                        query_for_retrieval,
                        limit=limit,
                        scope=effective_scope,
                        include_global=include_global,
                    ),
                ),
                (
                    "keyword",
                    lambda: keyword_recall(
                        self.backend,
                        query_for_retrieval,
                        limit=limit,
                        scope=effective_scope,
                        include_global=include_global,
                    ),
                ),
                (
                    "temporal",
                    lambda: temporal_recall(
                        self.backend,
                        limit=limit,
                        scope=effective_scope,
                        include_global=include_global,
                    ),
                ),
                (
                    "graph",
                    lambda: graph_recall(
                        self.backend,
                        query_for_retrieval,
                        limit=limit,
                        scope=effective_scope,
                        include_global=include_global,
                    ),
                ),
            ]

        # Over-fetch: ineligible rows (expired, wrong tag, missing evidence)
        # must not consume a strategy's cutoff and hide an eligible answer.
        fetch_limit = None if eff is None else min(max(eff * 8, eff + 16), 500)
        strat_fns = _strategy_calls(fetch_limit)
        strategy_errors: dict[str, str] = {}

        # If planner is enabled, compute which strategies are active.
        # We need keyword_top_score to decide temporal, so run in two passes.
        strat_map: dict[str, list[tuple]] = {}
        if use_planner:
            # Run keyword first to get top score
            from luminary_memory.recall.planner import plan_strategies as _plan

            # Run keyword in isolation
            kw_rows: list[tuple] = []
            try:
                kw_rows = strat_map["keyword"] = strat_fns[1][1]()
            except Exception as exc:  # noqa: BLE001 -- reported, never silent
                strategy_errors["keyword"] = type(exc).__name__
                kw_rows = strat_map["keyword"] = []
            kw_rows = [row for row in kw_rows if row and is_current(row[0])]
            strat_map["keyword"] = kw_rows
            top_kw = float(kw_rows[0][1]) if kw_rows else None
            enabled = _plan(query_for_retrieval, keyword_top_score=top_kw, planner=True,
                            keyword_threshold=planner_threshold)
            # Run remaining strategies, skipping those disabled by planner
            for name, fn in strat_fns:
                if name == "keyword":
                    continue
                if enabled is not None and name not in enabled:
                    strat_map[name] = []
                    continue
                try:
                    strat_map[name] = fn()
                except Exception as exc:  # noqa: BLE001 -- reported, never silent
                    strategy_errors[name] = type(exc).__name__
                    strat_map[name] = []
            # Restore fixed order for fusion
            for name, _ in strat_fns:
                strategies.append(strat_map.get(name, []))
        else:
            for name, fn in strat_fns:
                try:
                    strategies.append(fn())
                except Exception as exc:  # noqa: BLE001 -- reported, never silent
                    strategy_errors[name] = type(exc).__name__
                    strategies.append([])

        # Scope/tag/status filtering happens before fusion and before any
        # fallback.  This is intentionally duplicated defensively for custom
        # backends whose search methods do not yet understand scope.
        allowed_ids: set[int] | None = None
        if tags:
            by_tags = getattr(self.backend, "by_tags", None)
            if callable(by_tags):
                try:
                    allowed_ids = by_tags(
                        list(tags),
                        match="all" if tag_mode in {"all", "strict"} else "any",
                        scope=effective_scope,
                        include_global=include_global,
                    )
                except TypeError:
                    candidate_ids = by_tags(list(tags))
                    allowed_ids = {
                        memory.id
                        for memory in self.backend.all()
                        if memory.id in candidate_ids
                        and memory_matches_scope(
                            memory,
                            effective_scope,
                            include_global=include_global,
                            active_only=False,
                        )
                    }
            else:
                wanted = set(tags)
                allowed_ids = {
                    m.id
                    for m in self.backend.all()
                    if m.id is not None
                    and memory_matches_scope(m, effective_scope, include_global=include_global)
                    and (wanted <= set(m.tags or []) if tag_mode in {"all", "strict"} else wanted & set(m.tags or []))
                }

        evidence_required = bool(getattr(self.settings, "evidence_required", False))

        def _has_required_evidence(memory: Memory) -> bool:
            """Require a content quote or native-verified original user evidence."""
            quote = " ".join(str(memory.evidence_quote or "").split()).casefold()
            content = " ".join(str(memory.content or "").split()).casefold()
            native = (memory.metadata or {}).get("native_evidence")
            # This marker is created after source validation by the native bridge;
            # tool-supplied metadata is never passed through that boundary.
            native_user = isinstance(native, dict) and native.get("origin") in {
                "user", "operator", "curated_user",
            }
            return bool(quote and content and (quote in content or native_user))

        recall_now = datetime.now(UTC)

        def _is_current(memory: Memory) -> bool:
            if not is_current(memory, now=recall_now, include_conflicted=include_conflicted):
                return False
            if not memory_matches_scope(
                memory,
                effective_scope,
                include_global=include_global,
                active_only=False,
            ):
                return False
            if allowed_ids is not None and memory.id not in allowed_ids:
                return False
            return not is_noise_memory(memory.content)

        def _hydrate(memories: list[Memory]) -> list[Memory]:
            """Turn lean backend fallback rows into complete public objects."""
            ids = [memory.id for memory in memories if memory.id is not None]
            get_many = getattr(self.backend, "get_many", None)
            if not ids or get_many is None:
                return memories
            try:
                full = get_many(ids)
            except Exception:
                logger.debug("could not hydrate fallback memories", exc_info=True)
                return memories
            return [full.get(memory.id, memory) for memory in memories]

        evidence_candidates_seen = 0
        if evidence_required:
            evidence_candidates_seen = sum(
                1
                for strat in strategies
                for row in strat
                if row
                and _is_current(row[0])
                and not _has_required_evidence(row[0])
            )

        def _eligible(rows: list[tuple]) -> list[tuple]:
            return [
                row
                for row in rows
                if row
                and _is_current(row[0])
                and (not evidence_required or _has_required_evidence(row[0]))
            ]

        raw_strategies = [list(rows) for rows in strategies]
        strategies = [_eligible(rows) for rows in raw_strategies]

        # A strategy page can be saturated by ineligible rows (expired, wrong
        # tag, missing evidence). When the eligible set is still short, ask the
        # strategy once more without a limit instead of answering from a
        # truncated pool. Strategies the planner disabled stayed empty and are
        # not re-enabled here.
        if (
            eff is not None
            and sum(len(rows) for rows in strategies) < eff
            and any(
                fetch_limit is not None and len(rows) >= fetch_limit
                for rows in raw_strategies
            )
        ):
            # shortcut: widen to 2,000 rows, not every row; a miss used to decode the whole
            # store (6 s at 20,000 memories). Raise it if eligible rows sit deeper than that.
            for index, (name, fn) in enumerate(_strategy_calls(_WIDEN_LIMIT)):
                if not raw_strategies[index]:
                    continue
                try:
                    widened = fn()
                except Exception as exc:  # noqa: BLE001 -- reported, never silent
                    strategy_errors[name] = type(exc).__name__
                    continue
                if len(widened) > len(raw_strategies[index]):
                    raw_strategies[index] = widened
                    strategies[index] = _eligible(widened)

        # Conflict rows are intentionally excluded from normal candidate
        # generation. An explicit diagnostic request may include them, but
        # only after scope/tag/time checks and a direct lexical support check;
        # this prevents unresolved claims from becoming silent answers.
        if include_conflicted:
            import re

            query_terms = set(
                re.findall(r"[a-z0-9][a-z0-9_./:+#@=-]*", query_for_retrieval.casefold())
            )
            existing_ids = {
                memory.id
                for strategy in strategies
                for row in strategy
                for memory in [row[0]]
                if memory.id is not None
            }
            extras: list[tuple] = []
            for memory in self.backend.all():
                if memory.id in existing_ids or memory.status != "conflicted":
                    continue
                if not _is_current(memory) or not query_terms:
                    continue
                if evidence_required and not _has_required_evidence(memory):
                    continue
                content_terms = set(
                    re.findall(r"[a-z0-9][a-z0-9_./:+#@=-]*", memory.content.casefold())
                )
                overlap = len(query_terms & content_terms) / len(query_terms)
                if overlap > 0:
                    extras.append((memory, overlap, "keyword"))
            strategies[1].extend(extras)

        id_to_mem: dict[int, Memory] = {}
        raw_scores: dict[int, dict[str, float]] = {}
        strategies_hit: dict[str, int] = {}
        ranked_lists: list[list[int]] = []
        for strat in strategies:
            ranked_lists.append([m.id for m, _, _ in strat if m.id is not None])
            for m, score, label in strat:
                if m.id is None:
                    continue
                strategies_hit[label] = strategies_hit.get(label, 0) + 1
                id_to_mem[m.id] = m
                per_strategy = raw_scores.setdefault(m.id, {})
                per_strategy[label] = max(float(score), per_strategy.get(label, float("-inf")))

        fused = reciprocal_rank_fusion(
            ranked_lists,
            k=rrf_k,
            weights=self.settings.strategy_weights,
            strategy_labels=[name for name, _ in strat_fns],
        )
        scored: list[tuple[Memory, float]] = [
            (id_to_mem[mid], score) for mid, score in fused if mid in id_to_mem
        ]

        # Importance boost: high-importance memories (durable rules, critical
        # facts) get a ranking bonus so they surface even when the query only
        # loosely matches. Importance alone never tops an exact match, but it
        # lifts critical rules above weak-but-recent noise.
        if scored:
            boost = self.settings.importance_recall_boost
            if boost > 1.0:
                scored = [
                    (m, s * (boost if float(getattr(m, "importance", 0.5)) >= 0.8 else 1.0))
                    for m, s in scored
                ]
                scored.sort(key=lambda x: -x[1])

        if not scored:
            if strategy_errors and all(not rows for rows in strategies):
                return RecallResult(
                    memories=[],
                    scores=[],
                    strategies_hit=strategies_hit,
                    status="unavailable",
                    reason="all_strategies_failed",
                )
            if evidence_required and evidence_candidates_seen:
                return RecallResult(
                    memories=[],
                    scores=[],
                    strategies_hit=strategies_hit,
                    status="abstain" if strict_policy else "empty",
                    reason="missing_evidence",
                )
            if strict_policy:
                return RecallResult(
                    memories=[],
                    scores=[],
                    strategies_hit=strategies_hit,
                    status="abstain",
                    reason="no_supported_candidate",
                )
            imp_min = float(getattr(self.settings, "prune_min_importance", 0.2) or 0.2)
            top_by = getattr(self.backend, "top_by_importance", None)
            try:
                important = top_by(
                    top_n=(eff or 5),
                    min_importance=imp_min,
                    scope=effective_scope,
                    include_global=include_global,
                ) if top_by is not None else []
            except TypeError:
                if top_by:
                    important = [
                        memory
                        for memory in self.backend.all()
                        if float(getattr(memory, "importance", 0.0) or 0.0) >= imp_min
                        and memory_matches_scope(
                            memory,
                            effective_scope,
                            include_global=include_global,
                            active_only=False,
                        )
                    ]
                    important.sort(
                        key=lambda memory: (
                            -float(getattr(memory, "importance", 0.0) or 0.0),
                            -int(getattr(memory, "access_count", 0) or 0),
                            -(int(memory.id) if memory.id is not None else 0),
                        )
                    )
                    important = important[: eff or None]
                else:
                    important = []
            important = _hydrate(important)
            important = [
                m
                for m in important
                if _is_current(m)
                and (not evidence_required or _has_required_evidence(m))
            ]
            if important:
                return RecallResult(
                    memories=important,
                    scores=[float(getattr(m, "importance", 0.5) or 0.5) * 0.1 for m in important],
                    strategies_hit={**strategies_hit, "importance_fallback": len(important)},
                    status="fallback",
                    reason="importance_fallback",
                )
            fallback = temporal_recall(
                self.backend,
                limit=eff or 5,
                scope=effective_scope,
                include_global=include_global,
            )
            fallback = [
                row
                for row in fallback
                if _is_current(row[0])
                and (not evidence_required or _has_required_evidence(row[0]))
            ]
            fallback_pairs: list[tuple] = [(m, s * 0.1) for m, s, _label in fallback]
            if fallback_pairs:
                return RecallResult(
                    memories=[m for m, _s in fallback_pairs],
                    scores=[s for _m, s in fallback_pairs],
                    strategies_hit={**strategies_hit, "temporal_fallback": len(fallback_pairs)},
                    status="fallback",
                    reason="temporal_fallback",
                )
            return RecallResult(memories=[], scores=[], strategies_hit=strategies_hit, status="empty")

        def _token_set(value: str) -> set[str]:
            import re

            tokens = re.findall(r"[^\W_][\w./:+#@=-]*", (value or "").casefold(), re.UNICODE)
            # The pattern above keeps `.` `:` `/` so identifiers such as
            # `gpt-4o` and `https://host/path` survive as one token, but it
            # also swallows sentence-final punctuation. Without this strip the
            # last word of every memory ("production.", "cluster.") can never
            # match a query token, which silently zeroes lexical coverage for
            # exactly the words that carry the fact.
            cleaned = (token.strip(".,;:!?") for token in tokens)
            return {token for token in cleaned if len(token) >= 2}

        query_tokens = _token_set(query_for_retrieval)
        content_query_tokens = query_tokens - _QUERY_STOPWORDS
        semantic_floor = semantic_support_floor(
            getattr(self.settings, "embedding_model", None)
        )
        def _signal_confidence(memory: Memory) -> float:
            signals = raw_scores.get(memory.id or -1, {})
            semantic_score = float(signals.get("semantic", 0.0))
            # Constant/degenerate vectors are common in test doubles and do
            # not constitute semantic evidence.
            usable_embedding = _has_usable_embedding(memory)
            if not usable_embedding:
                semantic_score = 0.0
            semantic_score = max(0.0, min(1.0, semantic_score))
            keyword_score = max(0.0, min(1.0, float(signals.get("keyword", 0.0))))
            lexical = 0.0
            content_tokens = _token_set(memory.content)
            if query_tokens:
                lexical = len(query_tokens & content_tokens) / len(query_tokens)
            coverage = 0.0
            if content_query_tokens:
                coverage = len(content_query_tokens & (content_tokens - _QUERY_STOPWORDS)) / len(
                    content_query_tokens
                )
            identifier_tokens = {
                token for token in query_tokens if any(char in token for char in "+-/:.@=#")
            }
            identifier_hit = any(
                token in memory.content.casefold() for token in identifier_tokens
            )
            # One generic-token FTS hit is not enough to support a fact. Treat
            # keyword/semantic signals as strong only with meaningful lexical
            # coverage, unless dense similarity clears the floor measured for
            # this embedding model. This is the abstention guard for "office
            # WiFi password" when the store only knows an office coffee machine.
            if lexical < 0.5:
                keyword_score = 0.0
                if semantic_score < semantic_floor:
                    semantic_score = 0.0
            if identifier_hit:
                lexical = max(lexical, 0.85)
            strategy_bonus = min(1.0, max(0, len(signals) - 1) / 2.0)
            # Dense similarity is the only signal measured on a calibrated
            # scale; keyword and graph scores saturate (an FTS bm25 of 2.6 and
            # a graph weight of 8.0 both normalise to 1.0), so letting `max`
            # pick them lets one shared word outrank the question itself.
            # Measured on the extended fixture: every correct answer scores
            # >= 0.6439 on the semantic scale and every confident wrong answer
            # <= 0.5991, but the wrong ones carried keyword 2.6 and graph 8.0.
            # Semantic therefore decides support whenever it is usable, and the
            # lexical/graph signals only stand in when it is not (test doubles
            # and rows without a usable embedding).
            if usable_embedding:
                # Dense similarity is the only signal on a calibrated scale, so
                # it decides support whenever a real embedding exists. The
                # floor applies to the final support, not only to thin lexical
                # coverage: previously a candidate sharing 3/5 tokens — two of
                # them "the" and "is" — skipped the floor and answered on
                # semantic 0.5436. Keyword and graph scores saturate (an FTS
                # bm25 of 2.6 and a graph weight of 8.0 both normalise to 1.0),
                # so they may not outrank the question itself.
                if semantic_score >= semantic_floor:
                    support = semantic_score
                elif coverage >= 0.5:
                    # A short question can sit below the model's floor even
                    # when the memory literally answers it ("What is the deploy
                    # target?" against "… deploy target is a private cluster").
                    # Content-word coverage is the stand-in, and it is only
                    # consulted below the floor: a row that shares half the
                    # question's content words is addressing the question, and
                    # a row that shares none still abstains.
                    support = coverage
                else:
                    support = 0.0
            else:
                # No usable embedding (test doubles, legacy rows): fall back to
                # the lexical signals, which need no calibrated scale.
                support = max(keyword_score, lexical)
            base = (
                0.75 * (support * support)
                + 0.10 * strategy_bonus
                + 0.15 * float(
                    memory.confidence if memory.confidence is not None else 1.0
                )
            )
            return max(0.0, min(1.0, base))

        def _lexical_coverage(memory: Memory) -> float:
            if not query_tokens:
                return 0.0
            return len(query_tokens & _token_set(memory.content)) / len(query_tokens)

        # A candidate found by keyword or graph but outside the semantic page
        # still gets its true similarity to the question. A zero here would make
        # a supported paraphrase look unsupported.
        unscored = [
            memory
            for memory, _ in scored
            if memory.id is not None and "semantic" not in raw_scores.get(memory.id, {})
        ]
        if unscored:
            try:
                query_vector = self.engine.embed(query_for_retrieval)
            except Exception:  # noqa: BLE001 -- semantic signal stays absent
                query_vector = None
            if query_vector:
                norm = math.sqrt(sum(value * value for value in query_vector))
                if norm:
                    for memory in unscored:
                        embedding = memory.embedding or []
                        if len(embedding) != len(query_vector):
                            _warn_dimension_mismatch(len(embedding), len(query_vector))
                            continue
                        vector_norm = math.sqrt(sum(value * value for value in embedding))
                        if not vector_norm:
                            continue
                        dot = sum(a * b for a, b in zip(embedding, query_vector))
                        similarity = max(0.0, min(1.0, dot / (vector_norm * norm)))
                        raw_scores.setdefault(memory.id, {})["semantic"] = similarity

        confidence_by_id = {m.id: _signal_confidence(m) for m, _ in scored if m.id is not None}
        # A weakly-grounded row is redundant next to a strongly-grounded one:
        # it adds no answer the store can stand behind, only noise. Measured on
        # the exact-deploy question, the correct memory shares 5/7 query tokens
        # while an off-topic API-reference row shares 2/7, yet dense similarity
        # alone ranks the row 0.7098 against the answer's 0.9206. Drop rows
        # whose lexical overlap is thin when a well-grounded answer exists.
        strong_lexical = any(
            _lexical_coverage(memory) >= 0.5 and confidence_by_id.get(memory.id, 0.0) > 0.0
            for memory, _ in scored
        )
        if strong_lexical:
            kept = [
                (memory, score)
                for memory, score in scored
                if _lexical_coverage(memory) >= 0.5
                or confidence_by_id.get(memory.id, 0.0) <= 0.0
            ]
            if kept:
                scored = kept
        scored.sort(key=lambda pair: confidence_by_id.get(pair[0].id, 0.0), reverse=True)
        top_confidence = confidence_by_id.get(scored[0][0].id, 0.0) if scored else 0.0
        if strict_policy:
            min_conf = float(getattr(self.settings, "abstention_min_confidence", 0.34))
            min_margin = float(getattr(self.settings, "abstention_min_margin", 0.04))
            # The calibrated gate is only meaningful for rows whose embedding is
            # real. A row without a usable vector is scored from lexical signals
            # that have no calibrated scale, so it keeps the conservative gate
            # instead of inheriting a lower one measured on dense similarity.
            if scored and not _has_usable_embedding(scored[0][0]):
                min_conf = max(min_conf, DEFAULT_ABSTENTION_CONFIDENCE)
            candidate_floor = max(min_conf, top_confidence * 0.55)
            scored = [
                (memory, score)
                for memory, score in scored
                if confidence_by_id.get(memory.id, 0.0) >= candidate_floor
            ]
            if not scored:
                return RecallResult(
                    memories=[],
                    scores=[],
                    strategies_hit=strategies_hit,
                    status="abstain",
                    reason="low_confidence_or_ambiguous",
                    confidence=top_confidence,
                )
            scored.sort(key=lambda pair: confidence_by_id.get(pair[0].id, 0.0), reverse=True)
            top_confidence = confidence_by_id.get(scored[0][0].id, 0.0)
            second_confidence = confidence_by_id.get(scored[1][0].id, 0.0) if len(scored) > 1 else 0.0
            # The margin rule exists to stop an arbitrary pick between two
            # candidates that neither one supports. When the runner-up clears
            # the semantic floor on its own, the query has two answers rather
            # than an ambiguous one, and returning both is the honest result.
            second_supported = (
                len(scored) > 1
                and float(raw_scores.get(scored[1][0].id or -1, {}).get("semantic", 0.0))
                >= semantic_floor
            )
            if top_confidence < min_conf or (
                top_confidence < 0.6
                and top_confidence - second_confidence < min_margin
                and not second_supported
            ):
                return RecallResult(
                    memories=[],
                    scores=[],
                    strategies_hit=strategies_hit,
                    status="abstain",
                    reason="low_confidence_or_ambiguous",
                    confidence=top_confidence,
                )
        # Confidence decides eligibility; the configured weighted fusion and
        # importance boost decide order among the eligible candidates.
        scored.sort(key=lambda pair: pair[1], reverse=True)

        # Adaptive relevance cutoff (cliff detection): walk the fused scores
        # from the top and cut at the first steep drop (>= cliff_threshold,
        # default 45% relative drop between consecutive candidates). This
        # returns "the relevant ones" (fewer than the limit on a sparse store)
        # instead of always padding to the limit with weak matches, while a
        # dense relevant store keeps everything above the cliff (no
        # over-filtering).
        if scored and output_limit is not None:
            from itertools import pairwise

            keep = [scored[0]]
            for prev, cur in pairwise(scored):
                prev_s = confidence_by_id.get(prev[0].id, prev[1])
                cur_s = confidence_by_id.get(cur[0].id, cur[1])
                if prev_s > 0 and (prev_s - cur_s) / prev_s >= cliff_threshold:
                    break
                keep.append(cur)
            scored = keep

        scored = dedup_jaccard(scored, threshold=dedup_threshold)

        memories_ordered = [m for m, _ in scored]
        memories_ordered = truncate(memories_ordered, token_budget=budget)

        # Attach non-persisted snippet per recalled memory.
        try:
            from luminary_memory.recall.snippets import extract_snippet

            for m in memories_ordered:
                m.snippet = extract_snippet(m.content, query)
        except Exception:  # noqa: BLE001, S110
            pass

        id_to_fused = dict(fused)
        final_scores = [float(confidence_by_id.get(m.id, id_to_fused.get(m.id, 0.0))) for m in memories_ordered]

        # Mark recalled memories as accessed (batched — one UPDATE statement
        # instead of N per-row updates per turn).
        touch = getattr(self.backend, "touch_memories", None)
        touched_ids = [
            m.id
            for m in memories_ordered[:output_limit]
            if m.id is not None and self._is_mutable_scope(m)
        ]
        if touch is not None and touched_ids:
            try:
                touch(touched_ids)
            except Exception:  # noqa: BLE001, S110 -- bookkeeping is best-effort
                pass
            # Adaptive importance: a memory that keeps getting recalled should
            # climb toward the top of recall ranking, so
            # top_by_importance (ordered by importance desc) surfaces it next
            # turn. Re-estimate from the freshly-touched access_count +
            # last_accessed_at. Pinned rules are never downgraded.
            if self.settings.importance_auto:
                try:
                    self._reestimate_accessed_importance(touched_ids)
                except Exception:  # noqa: BLE001, S110 -- best-effort, never break recall
                    pass
        else:
            for m in memories_ordered[:output_limit]:
                if not self._is_mutable_scope(m):
                    continue
                m.access_count += 1
                m.last_accessed_at = datetime.now(UTC).isoformat()
                self.backend.update(m)

        trimmed = {k: v for k, v in strategies_hit.items() if v}
        selected = memories_ordered[:output_limit]
        provenance = [
            {
                "memory_id": m.id,
                "source": m.source,
                "source_id": m.source_id,
                "evidence_quote": m.evidence_quote,
                "observed_at": m.observed_at,
                "valid_from": m.valid_from,
                "valid_to": m.valid_to,
                "confidence": float(confidence_by_id.get(m.id, m.confidence)),
                "status": m.status,
            }
            for m in selected
        ]
        return RecallResult(
            memories=selected,
            scores=final_scores[:output_limit],
            strategies_hit=trimmed,
            status="ok",
            confidence=top_confidence,
            provenance=provenance,
        )
