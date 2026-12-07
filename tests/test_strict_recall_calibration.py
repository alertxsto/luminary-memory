"""Strict-recall calibration for natural paraphrases.

The abstention guard must block a query whose best match is merely
topically adjacent, without also blocking a correct paraphrase that happens to
share no surface tokens with the stored fact. Those two situations are only
separable on the semantic score, and where that boundary sits depends on the
embedding model, so the floor is model-scoped rather than one global constant.
"""

from __future__ import annotations

import math

from luminary_memory.api import MemoryClient
from luminary_memory.config import (
    DEFAULT_ABSTENTION_CONFIDENCE,
    DEFAULT_EMBEDDING_MODEL,
    Settings,
    abstention_confidence_floor,
    semantic_support_floor,
)

DIM = 16


def _unit(*components: float) -> list[float]:
    vector = [0.0] * DIM
    for index, value in enumerate(components):
        vector[index] = value
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


class _CalibratedEngine:
    """Returns vectors whose cosine to each memory is chosen by the test."""

    def __init__(self, vectors: dict[str, list[float]], default: list[float]):
        self._vectors = vectors
        self._default = default

    def embed(self, text: str) -> list[float]:
        probe = str(text or "").casefold()
        # Query text arrives expanded, so match the longest configured prefix.
        for prefix in sorted(self._vectors, key=len, reverse=True):
            if probe.startswith(prefix):
                return list(self._vectors[prefix])
        return list(self._default)

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]


FACT = "Project Luminary deploy target is production."
DISTRACTOR = "The office has a coffee machine on the second floor."


def _client(tmp_path, *, model: str, query_vector: list[float]) -> MemoryClient:
    engine = _CalibratedEngine(
        {
            FACT.casefold(): _unit(1.0),
            DISTRACTOR.casefold(): _unit(0.0, 1.0),
            "current deployment destination": query_vector,
            "what is the office wifi password": query_vector,
        },
        default=_unit(0.0, 0.0, 1.0),
    )
    settings = Settings(
        db_path=str(tmp_path / "calibration.db"),
        embedding_model=model,
        strict_recall=True,
        evidence_required=True,
        rule_auto_replace=False,
    )
    return MemoryClient(settings=settings, engine=engine)


def _seed(client: MemoryClient) -> None:
    client.ingest(FACT, source="runbook", evidence_quote="deploy target is production")
    client.ingest(DISTRACTOR, source="facilities", evidence_quote="coffee machine on floor 2")


def test_paraphrase_with_no_shared_tokens_is_not_abstained(tmp_path):
    # cos(query, fact) = 0.76, cos(query, distractor) = 0.42: above the measured
    # 0.635 floor, with no shared surface token to corroborate it.
    client = _client(
        tmp_path, model="BAAI/bge-small-en-v1.5", query_vector=_unit(0.76, 0.42, 0.50)
    )
    try:
        _seed(client)
        result = client.recall("Current deployment destination", strict=True)

        assert result.status == "ok"
        assert [memory.content for memory in result.memories] == [FACT]
        assert 0.0 <= result.confidence <= 1.0
    finally:
        client.close()


def test_adjacent_but_unanswered_query_still_abstains(tmp_path):
    # cos(query, fact) = 0.60 sits below the calibrated floor (0.635, measured
    # between the highest no-answer score 0.5991 and the lowest answer score
    # 0.6439): nothing in the store actually answers this, so the guard must
    # still fire.
    client = _client(
        tmp_path, model="BAAI/bge-small-en-v1.5", query_vector=_unit(0.60, 0.55, 0.58)
    )
    try:
        _seed(client)
        result = client.recall("What is the office WiFi password", strict=True)

        assert result.status == "abstain"
        assert result.memories == []
    finally:
        client.close()


def test_uncalibrated_model_keeps_the_conservative_floor(tmp_path):
    # The same evidence that answers on a calibrated model must not answer on a
    # model whose score distribution was never measured.
    client = _client(
        tmp_path, model="someone/unknown-embedding", query_vector=_unit(0.76, 0.42, 0.50)
    )
    try:
        _seed(client)
        result = client.recall("Current deployment destination", strict=True)

        assert result.status == "abstain"
        assert result.memories == []
    finally:
        client.close()


def test_floor_resolution_is_model_scoped():
    # 0.74 is the measured value: on the controlled fixtures it is the lowest
    # floor that stops a grounded but off-topic row from being returned while
    # still answering the exact and paraphrased deploy questions. See
    # benchmarks/README.md for the sweep.
    assert semantic_support_floor("BAAI/bge-small-en-v1.5") == 0.635
    assert semantic_support_floor("someone/unknown-embedding") == 0.78
    assert semantic_support_floor(None) == 0.78


def test_default_model_is_multilingual_and_calibrated():
    # An English-only default cannot answer a question asked in the language the
    # user actually writes in, so the shipped default has to be multilingual and
    # has to carry its own measured floor and abstention gate.
    assert DEFAULT_EMBEDDING_MODEL == (
        "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
    )
    assert semantic_support_floor(DEFAULT_EMBEDDING_MODEL) == 0.39
    assert abstention_confidence_floor(DEFAULT_EMBEDDING_MODEL) == 0.27


def test_abstention_gate_is_model_scoped():
    # The gate is the score of a candidate that only just clears the floor, so a
    # model whose supports sit lower needs a lower gate. An unmeasured model
    # keeps the conservative value.
    assert abstention_confidence_floor("BAAI/bge-small-en-v1.5") == 0.34
    assert abstention_confidence_floor("someone/unknown-embedding") == (
        DEFAULT_ABSTENTION_CONFIDENCE
    )
    assert abstention_confidence_floor(None) == DEFAULT_ABSTENTION_CONFIDENCE


def test_multilingual_floor_answers_a_paraphrase_the_english_floor_rejects(tmp_path):
    # cos(query, fact) = 0.47 is below the English model's 0.635 floor but above
    # the multilingual model's 0.39 floor. The same evidence must answer on the
    # model that was measured for it.
    client = _client(
        tmp_path,
        model="sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
        query_vector=_unit(0.47, 0.30, 0.83),
    )
    try:
        _seed(client)
        result = client.recall("Current deployment destination", strict=True)

        assert result.status == "ok"
        assert [memory.content for memory in result.memories] == [FACT]
    finally:
        client.close()


# --- Consumer-visible regressions from the measured gold fixtures -----------
#
# These pin *which memories come back*, not a score formula: the vectors below
# are the cosines the real default model actually produces on
# ``benchmarks/gold_*.jsonl`` (measured 2026-12-07, revision 4ee8d06). The
# fixture run itself is excluded from the unit suite because it needs the ONNX
# model; these keep the same decisions covered deterministically.

DEPLOY_FACT = "Project Luminary deploy target is production."
DARK_MODE = "User prefers dark mode for the dashboard."
LANGUAGE_PREF = "User prefers Indonesian explanations with concise bullet points."
COFFEE = "The office has a coffee machine on the second floor."


def _multi_vector_client(tmp_path, model: str, vectors: dict[str, list[float]],
                         query_vectors: dict[str, list[float]]) -> MemoryClient:
    engine = _CalibratedEngine({**vectors, **query_vectors}, default=_unit(0.0, 0.0, 0.0, 1.0))
    settings = Settings(
        db_path=str(tmp_path / "multi.db"),
        embedding_model=model,
        strict_recall=True,
        evidence_required=True,
        rule_auto_replace=False,
    )
    return MemoryClient(settings=settings, engine=engine)


def test_latest_only_paraphrase_keeps_the_current_deploy_fact_visible(tmp_path):
    # Measured cosines on the micro fixture: "Current deployment destination"
    # scores 0.5132 against the current deploy fact, 0.1946 against an
    # unrelated row. A previous global 0.78 floor dropped the fact; the
    # model-scoped 0.39 floor keeps it and abstains on the unrelated row.
    client = _multi_vector_client(
        tmp_path,
        model="sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
        vectors={
            DEPLOY_FACT.casefold(): _unit(1.0),
            COFFEE.casefold(): _unit(0.0, 1.0),
        },
        query_vectors={
            # 0.5132 to the fact, 0.1946 to the coffee row: unit() normalizes,
            # so the ratio, not the raw magnitude, sets both cosines.
            "current deployment destination": _unit(0.5132, 0.1946, 0.8353),
        },
    )
    try:
        client.ingest(DEPLOY_FACT, source="runbook", evidence_quote=DEPLOY_FACT)
        client.ingest(COFFEE, source="facilities", evidence_quote=COFFEE)

        result = client.recall("Current deployment destination", strict=True)

        assert result.status == "ok"
        assert [memory.content for memory in result.memories] == [DEPLOY_FACT]
        assert 0.0 <= result.confidence <= 1.0
    finally:
        client.close()


def test_preference_question_returns_the_dark_mode_fact(tmp_path):
    # Measured 0.4923 against the dark-mode preference and 0.2567 against the
    # Indonesian-language preference — the two are close on surface wording but
    # only one answers "what display theme".
    client = _multi_vector_client(
        tmp_path,
        model="sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
        vectors={
            DARK_MODE.casefold(): _unit(1.0),
            LANGUAGE_PREF.casefold(): _unit(0.0, 1.0),
        },
        query_vectors={
            "what display theme does the user prefer": _unit(0.4923, 0.2567, 0.8321),
        },
    )
    try:
        client.ingest(DARK_MODE, source="user", evidence_quote=DARK_MODE)
        client.ingest(LANGUAGE_PREF, source="user", evidence_quote=LANGUAGE_PREF)

        result = client.recall("What display theme does the user prefer?", strict=True)

        assert result.status == "ok"
        assert DARK_MODE in [memory.content for memory in result.memories]
    finally:
        client.close()


def test_unanswerable_question_abstains_at_the_measured_top_score(tmp_path):
    # The negative half of the same fixture pair: "What is the office WiFi
    # password?" has no in-scope answer, and its best row scores 0.3528 — below
    # the 0.39 floor, so strict recall must abstain with no returned facts.
    client = _multi_vector_client(
        tmp_path,
        model="sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
        vectors={
            COFFEE.casefold(): _unit(1.0),
            DEPLOY_FACT.casefold(): _unit(0.0, 1.0),
        },
        query_vectors={
            "what is the office wifi password": _unit(0.3528, 0.2174, 0.9102),
        },
    )
    try:
        client.ingest(COFFEE, source="facilities", evidence_quote=COFFEE)
        client.ingest(DEPLOY_FACT, source="runbook", evidence_quote=DEPLOY_FACT)

        result = client.recall("What is the office WiFi password?", strict=True)

        assert result.status == "abstain"
        assert result.memories == []
    finally:
        client.close()
