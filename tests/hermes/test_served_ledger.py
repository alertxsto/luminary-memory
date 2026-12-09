"""A recalled memory enters a session's context once; it is eligible again only after the
context is rebuilt. Hermes replays an injected block on later turns, so repeating it
would only duplicate it."""

from types import SimpleNamespace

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
