import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.service.knowledge as knowledge_service
from app.main import app
from app.service import llm
from support import make_session, reset_db

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_db():
    reset_db()
    yield
    reset_db()


def patch_bases(monkeypatch, existing=("kb1", "kb2")):
    calls = {"exists": [], "retrieve": []}

    def fake_exists(name):
        calls["exists"].append(name)
        return name in existing

    def fake_retrieve(question, *, top_k=None, collection=None, mode=None):
        calls["retrieve"].append((question, collection, top_k, mode))
        return [{"text": f"{collection} 资料", "source": "doc.md", "score": 0.9}]

    monkeypatch.setattr(knowledge_service, "collection_exists", fake_exists)
    monkeypatch.setattr(knowledge_service, "retrieve", fake_retrieve)
    return calls


class FakeSyncCompletions:
    def __init__(self, content="回答"):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=self.content, tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def patch_llm(monkeypatch):
    completions = FakeSyncCompletions()
    monkeypatch.setattr(
        llm, "_client", SimpleNamespace(chat=SimpleNamespace(completions=completions))
    )
    return completions


def test_builtin_agents_list_binding_and_mark_builtin(monkeypatch):
    patch_bases(monkeypatch)
    listed = client.get("/api/agents").json()
    pantry = next(item for item in listed if item["name"] == "pantry")

    assert pantry["builtin"] is True
    assert pantry["bases"] == []

    saved = client.put("/api/agents/pantry/knowledge", json={"bases": [" kb1 ", "kb1"]})
    assert saved.status_code == 200
    assert saved.json() == {"name": "pantry", "bases": ["kb1"]}

    listed2 = client.get("/api/agents").json()
    pantry2 = next(item for item in listed2 if item["name"] == "pantry")
    assert pantry2["bases"] == ["kb1"]


def test_bind_validation_and_unknown_agent(monkeypatch):
    calls = patch_bases(monkeypatch, existing=("kb1",))

    assert client.put("/api/agents/nope/knowledge", json={"bases": ["kb1"]}).status_code == 404
    too_many = client.put(
        "/api/agents/pantry/knowledge",
        json={"bases": [f"k{i}" for i in range(6)]},
    )
    assert too_many.status_code == 400
    missing = client.put("/api/agents/pantry/knowledge", json={"bases": ["kb1", "nope"]})
    assert missing.status_code == 404
    assert "nope" in missing.json()["detail"]
    assert calls["retrieve"] == []


def test_unbinding_clears_bases(monkeypatch):
    patch_bases(monkeypatch)
    client.put("/api/agents/pantry/knowledge", json={"bases": ["kb1"]})
    resp = client.put("/api/agents/pantry/knowledge", json={"bases": []})
    assert resp.status_code == 200
    assert resp.json()["bases"] == []
    pantry = next(item for item in client.get("/api/agents").json() if item["name"] == "pantry")
    assert pantry["bases"] == []


def test_chat_uses_bound_bases_for_builtin_agent(monkeypatch):
    calls = patch_bases(monkeypatch)
    client.put("/api/agents/pantry/knowledge", json={"bases": ["kb2"]})
    session_id = make_session()
    completions = patch_llm(monkeypatch)

    resp = client.post(
        "/api/chat",
        json={"q": "鸡蛋放哪", "session_id": session_id, "knowledge_bases": ["kb1"]},
    )

    assert resp.status_code == 200
    assert resp.json()["knowledge"]["bases"] == ["kb2"]
    assert calls["retrieve"] == [("鸡蛋放哪", "kb2", 5, "hybrid")]
    assert "kb2 资料" in completions.calls[0]["messages"][0]["content"]


def test_chat_without_binding_keeps_request_bases_fallback(monkeypatch):
    calls = patch_bases(monkeypatch)
    session_id = make_session()
    patch_llm(monkeypatch)

    resp = client.post(
        "/api/chat",
        json={"q": "问题", "session_id": session_id, "knowledge_bases": ["kb1"]},
    )

    assert resp.status_code == 200
    assert resp.json()["knowledge"]["bases"] == ["kb1"]
    assert calls["retrieve"] == [("问题", "kb1", 5, "hybrid")]
