"""Curation through the host agent's model needs no base URL, model id or key."""
from types import SimpleNamespace
from unittest.mock import patch

from luminary_memory.ingest.llm import HostLLMEnricher, OpenAICompatibleEnricher


def _enricher(reply, calls):
    def complete(messages, max_tokens, timeout):
        calls.append((messages, max_tokens, timeout))
        return reply, {"usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}}

    return HostLLMEnricher(complete, timeout=5, max_tokens=64)


def test_enrich_runs_on_the_host_model_and_never_opens_a_connection():
    calls = []
    enricher = _enricher('{"worth_saving": true, "summary": "Deploys go to staging first."}', calls)
    with patch("requests.post", side_effect=AssertionError("must not use HTTP")):
        result = enricher.enrich("User: where do we deploy?\nAssistant: staging first.")
    assert result.error is None
    assert result.summary == "Deploys go to staging first."
    assert len(calls) == 1 and calls[0][1:] == (64, 5)


def test_review_paths_are_not_short_circuited_without_a_base_url():
    calls = []
    enricher = _enricher("{}", calls)
    enricher.review_memories([SimpleNamespace(id=1, content="a", importance=0.5, tags=[], created_at="")])
    assert len(calls) == 1


def test_usage_comes_from_the_host_report():
    calls = []
    enricher = _enricher("{}", calls)
    enricher._call_llm([{"role": "user", "content": "hi"}])
    snapshot = enricher.usage_snapshot()
    assert snapshot["calls"] == 1
    assert snapshot["total_tokens"] == 10


def test_host_failure_is_a_visible_error_not_a_saved_transcript():
    def complete(messages, max_tokens, timeout):
        raise RuntimeError("host model unavailable")

    result = HostLLMEnricher(complete).enrich("User: remember this\nAssistant: ok")
    assert result.error == "RuntimeError"
    assert result.summary is None


def test_provider_prefers_an_explicit_endpoint_then_the_host_model():
    from luminary_memory.hermes.provider import LuminaryMemoryProvider

    host = SimpleNamespace(complete=lambda *a, **k: None)
    provider = LuminaryMemoryProvider(host_llm=host)
    provider._config = {"ingest_llm": True, "llm_base_url": "", "llm_timeout": 5}
    assert isinstance(provider._build_enricher(), HostLLMEnricher)

    provider._config["llm_base_url"] = "https://example.test/v1"
    enricher = provider._build_enricher()
    assert type(enricher) is OpenAICompatibleEnricher

    provider._config["ingest_llm"] = False
    assert provider._build_enricher() is None

    # Outside a Hermes plugin context (pip entry point) there is no host model.
    bare = LuminaryMemoryProvider()
    bare._config = {"ingest_llm": True, "llm_base_url": ""}
    assert type(bare._build_enricher()) is OpenAICompatibleEnricher
