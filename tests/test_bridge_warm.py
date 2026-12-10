"""The native bridge must not pay the embedding model's start-up cost on every request."""

import io
import json
import os
import subprocess
import sys

import pytest

from luminary_memory.integrations import dispatch


class _Model:
    loads = 0

    def __init__(self, **kwargs):
        type(self).loads += 1

    def embed(self, texts):
        return [[0.25] * 8 for _ in texts]


@pytest.fixture
def native_env(tmp_path, monkeypatch):
    monkeypatch.delenv("LUMINARY_USER_ID", raising=False)
    monkeypatch.setenv("LUMINARY_DB_PATH", str(tmp_path / "m.db"))
    monkeypatch.setenv("LUMINARY_EMBEDDING_MODEL", "test/tiny")
    context = {"agent": "omp", "workspace": str(tmp_path), "session_id": "s1"}
    monkeypatch.setenv("LUMINARY_BRIDGE_CONTEXT", json.dumps(context))
    return context


def test_importing_the_bridge_does_not_load_the_embedding_runtime():
    code = "import sys, luminary_memory.integrations; sys.exit(1 if 'fastembed' in sys.modules else 0)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_the_embedding_model_loads_once_across_requests(native_env, monkeypatch):
    from luminary_memory.integrations import _engines

    _engines.clear()
    _Model.loads = 0
    monkeypatch.setattr("luminary_memory.embeddings.fastembed.TextEmbedding", _Model)
    for query in ("first question", "second question"):
        dispatch({**native_env, "action": "recall", "query": query})
    assert _Model.loads == 1


def _serve(frames):
    from luminary_memory.integrations import serve

    out = io.StringIO()
    serve(io.StringIO("".join(json.dumps(f) + "\n" for f in frames)), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_serve_answers_each_frame_in_order(native_env):
    replies = _serve([
        {"id": 1, "request": {**native_env, "action": "activity"}, "context": native_env},
        {"id": 2, "request": {**native_env, "action": "core"}, "context": native_env},
    ])
    assert [r["id"] for r in replies] == [1, 2]
    assert replies[0]["response"]["status"] == "ok"
    assert replies[1]["response"]["status"] == "ok"


def test_serve_does_not_leak_one_frames_context_into_the_next(native_env, monkeypatch):
    monkeypatch.delenv("LUMINARY_BRIDGE_CONTEXT")
    replies = _serve([
        {"id": 1, "request": {**native_env, "action": "core"}, "context": native_env},
        {"id": 2, "request": {**native_env, "action": "core"}},
    ])
    assert replies[0]["response"]["status"] == "ok"
    assert replies[1]["response"]["ok"] is False
    assert "LUMINARY_BRIDGE_CONTEXT" not in os.environ


def test_serve_survives_a_bad_frame(native_env):
    from luminary_memory.integrations import serve

    out = io.StringIO()
    serve(io.StringIO("not json\n" + json.dumps({"id": 7, "request": {**native_env, "action": "core"}, "context": native_env}) + "\n"), out)
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert lines[0]["response"]["reason"] == "invalid_request"
    assert lines[1]["id"] == 7 and lines[1]["response"]["status"] == "ok"


def test_serve_is_read_only(native_env):
    replies = _serve([
        {"id": 1, "request": {**native_env, "action": "remember", "text": "x"}, "context": native_env},
        {"id": 2, "request": {**native_env, "action": "forget", "memory_id": 1}, "context": native_env},
        {"id": 3, "request": {**native_env, "action": "promote", "memory_id": 1}, "context": native_env},
    ])
    assert [r["response"]["reason"] for r in replies] == ["read_only_bridge"] * 3


def test_serve_warm_loads_the_model_once_and_recall_reuses_it(native_env, monkeypatch):
    from luminary_memory.integrations import _engines

    _engines.clear()
    _Model.loads = 0
    monkeypatch.setattr("luminary_memory.embeddings.fastembed.TextEmbedding", _Model)
    replies = _serve([
        {"id": 1, "request": {"action": "warm"}},
        {"id": 2, "request": {**native_env, "action": "recall", "query": "anything"}, "context": native_env},
    ])
    assert replies[0]["response"]["status"] == "ok"
    assert _Model.loads == 1


def test_serve_picks_up_config_file_edits_between_requests(native_env, tmp_path, monkeypatch):
    from luminary_memory import integrations
    from luminary_memory.config import load_config_file

    config = tmp_path / "luminary.env"
    monkeypatch.setenv("LUMINARY_CONFIG_FILE", str(config))
    monkeypatch.setenv("LUMINARY_FROM_PROCESS", "process")
    seen = []

    def fake_dispatch(request):
        load_config_file()  # what the real dispatch does first
        seen.append((os.environ.get("LUMINARY_PROBE"), os.environ.get("LUMINARY_FROM_PROCESS")))
        return {"ok": True, "status": "ok", "reason": "", "message": "", "context": "",
                "memories": [], "stored": 0, "deleted": 0}

    monkeypatch.setattr(integrations, "dispatch", fake_dispatch)
    frame = json.dumps({"id": 1, "request": {"action": "core"}, "context": native_env}) + "\n"
    edits = iter(["one", "two", None])

    class Feed:
        """Edits the config file just before each request is read, like an operator would."""

        def readline(self, _limit=-1):
            value = next(edits, "done")
            if value == "done":
                return ""
            config.write_text(f"LUMINARY_PROBE={value}\nLUMINARY_FROM_PROCESS=file\n" if value else "")
            return frame

    from luminary_memory.integrations import serve

    serve(Feed(), io.StringIO())
    assert seen == [("one", "process"), ("two", "process"), (None, "process")]


def test_changing_the_embedding_model_replaces_the_cached_engine(native_env, monkeypatch):
    from luminary_memory.config import Settings
    from luminary_memory.integrations import _engine, _engines

    _engines.clear()
    first = _engine(Settings(embedding_model="test/a"))
    assert _engine(Settings(embedding_model="test/a")) is first
    _engine(Settings(embedding_model="test/b"))
    assert len(_engines) == 1  # the old model is released, not kept in memory beside the new one


def test_serve_survives_a_failing_warm_up(native_env, monkeypatch):
    def broken(_self, _text):
        raise OSError("offline and nothing cached")

    monkeypatch.setattr("luminary_memory.embeddings.fastembed.FastembedEngine.embed", broken)
    replies = _serve([
        {"id": 1, "request": {"action": "warm"}},
        {"id": 2, "request": {**native_env, "action": "core"}, "context": native_env},
    ])
    assert replies[0]["response"]["ok"] is False
    assert replies[1]["response"]["status"] == "ok"


def test_serve_speaks_utf8_whatever_the_locale(tmp_path):
    env = {**os.environ, "PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0", "LUMINARY_DB_PATH": str(tmp_path / "m.db")}
    frame = json.dumps({"id": "é", "request": {"action": "nope"}}, ensure_ascii=False) + "\n"
    out = subprocess.run([sys.executable, "-m", "luminary_memory.integrations", "bridge", "--serve"],
                         input=frame.encode("utf-8"), capture_output=True, env=env, timeout=60, check=False)
    assert json.loads(out.stdout.decode("utf-8"))["id"] == "é"


def test_serve_command_answers_core_and_exits_when_stdin_closes(tmp_path):
    # The real command line, not serve() directly: wiring, stream setup, exit on EOF.
    env = {**os.environ, "LUMINARY_DB_PATH": str(tmp_path / "m.db"), "LUMINARY_CONFIG_FILE": "none"}
    ctx = {"agent": "omp", "workspace": str(tmp_path), "session_id": "s"}
    frame = json.dumps({"id": 1, "request": {**ctx, "action": "core"}, "context": ctx}) + "\n"
    out = subprocess.run([sys.executable, "-m", "luminary_memory.integrations", "bridge", "--serve"],
                         input=frame.encode("utf-8"), capture_output=True, env=env, timeout=90, check=False)
    reply = json.loads(out.stdout.decode("utf-8"))
    assert out.returncode == 0
    assert reply["id"] == 1 and reply["response"]["ok"] is True
