import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.service.knowledge as knowledge_service
from app.agents.registry import get_agent
from app.core.config import config
from app.main import app
from app.service import llm
from support import make_session, reset_db, stored_messages

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_db():
    reset_db()
    yield
    reset_db()


class FakeSyncCompletions:
    def __init__(self, content="润色后的回答"):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=self.content, tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeAsyncCompletions:
    def __init__(self, content="润色后的回答"):
        self.content = content
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)

        async def agen():
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=self.content, tool_calls=None)
                    )
                ],
                usage=None,
            )

        return agen()


def patch_llm(monkeypatch, *, stream, content="润色后的回答"):
    completions = FakeAsyncCompletions(content) if stream else FakeSyncCompletions(content)
    client_obj = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    name = "_async_client" if stream else "_client"
    monkeypatch.setattr(llm, name, client_obj)
    return completions


def patch_knowledge(
    monkeypatch, *, existing=("kb1", "kb2"), hits_by_base=None, error=None
):
    calls = {"exists": [], "retrieve": []}

    def fake_exists(name):
        calls["exists"].append(name)
        return name in existing

    def fake_retrieve(question, *, top_k=None, collection=None, mode=None):
        calls["retrieve"].append((question, collection, top_k, mode))
        if error:
            raise error
        return list((hits_by_base or {}).get(collection, []))

    monkeypatch.setattr(knowledge_service, "collection_exists", fake_exists)
    monkeypatch.setattr(knowledge_service, "retrieve", fake_retrieve)
    return calls


def parse_sse(body: str):
    events = []
    for block in body.split("\n\n"):
        line = block.strip()
        if not line.startswith("data: "):
            continue
        payload = line[len("data: ") :]
        events.append(payload if payload == "[DONE]" else json.loads(payload))
    return events


HITS = {
    "kb1": [
        {"text": "退货政策：7 天无理由退货", "source": "policy.md", "score": 0.91},
        {"text": "低分片段", "source": "other.md", "score": 0.3},
    ],
    "kb2": [{"text": "发票说明：电子发票", "source": "invoice.md", "score": 0.85}],
}


def test_chat_injects_knowledge_and_returns_hits(monkeypatch):
    session_id = make_session()
    calls = patch_knowledge(monkeypatch, hits_by_base=HITS)
    completions = patch_llm(
        monkeypatch, stream=False, content="支持七天无理由退货。[来源：policy.md]"
    )

    resp = client.post(
        "/api/chat",
        json={
            "q": "怎么退货",
            "session_id": session_id,
            "knowledge_bases": ["kb1", "kb2"],
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["content"] == "支持七天无理由退货。[来源：policy.md]"
    assert data["knowledge"]["bases"] == ["kb1", "kb2"]
    assert [hit["base"] for hit in data["knowledge"]["hits"]] == ["kb1", "kb2", "kb1"]
    assert [hit["score"] for hit in data["knowledge"]["hits"]] == [0.91, 0.85, 0.3]

    system = completions.calls[0]["messages"][0]
    assert system["role"] == "system"
    assert "退货政策：7 天无理由退货" in system["content"]
    assert "[资料 1] 知识库：kb1；来源：policy.md" in system["content"]
    assert "润色组织最终回答" in system["content"]

    assert calls["exists"] == ["kb1", "kb2"]
    assert calls["retrieve"] == [
        ("怎么退货", "kb1", config.rag_top_k, "hybrid"),
        ("怎么退货", "kb2", config.rag_top_k, "hybrid"),
    ]


def test_stream_emits_knowledge_event_then_content(monkeypatch):
    session_id = make_session()
    patch_knowledge(monkeypatch, existing=("kb1",), hits_by_base=HITS)
    completions = patch_llm(monkeypatch, stream=True, content="支持七天无理由退货")

    resp = client.post(
        "/api/chat/stream",
        json={"q": "怎么退货", "session_id": session_id, "knowledge_bases": ["kb1"]},
    )

    assert resp.status_code == 200
    events = parse_sse(resp.text)
    assert events[0]["knowledge"]["bases"] == ["kb1"]
    assert events[0]["knowledge"]["hits"][0]["source"] == "policy.md"
    assert events[1:] == [{"content": "支持七天无理由退货"}, "[DONE]"]

    system = completions.calls[0]["messages"][0]["content"]
    assert "退货政策：7 天无理由退货" in system
    assert stored_messages() == [
        (session_id, "user", "怎么退货"),
        (session_id, "assistant", "支持七天无理由退货"),
    ]


def test_without_knowledge_bases_skips_retrieval_and_keeps_response_shape(monkeypatch):
    session_id = make_session()
    calls = patch_knowledge(monkeypatch)
    completions = patch_llm(monkeypatch, stream=False)

    resp = client.post("/api/chat", json={"q": "你好", "session_id": session_id})

    assert resp.status_code == 200
    assert "knowledge" not in resp.json()
    assert calls == {"exists": [], "retrieve": []}
    assert completions.calls[0]["messages"][0]["content"] == (
        get_agent("pantry").system_prompt()
    )


def test_stream_without_knowledge_bases_has_no_knowledge_event(monkeypatch):
    session_id = make_session()
    calls = patch_knowledge(monkeypatch)
    patch_llm(monkeypatch, stream=True, content="好的")

    resp = client.post(
        "/api/chat/stream", json={"q": "你好", "session_id": session_id}
    )

    assert resp.status_code == 200
    events = parse_sse(resp.text)
    assert events == [{"content": "好的"}, "[DONE]"]
    assert calls["retrieve"] == []


@pytest.mark.parametrize("stream", [False, True])
def test_unknown_knowledge_base_returns_404_without_llm_or_storage(monkeypatch, stream):
    session_id = make_session()
    patch_knowledge(monkeypatch, existing=("kb1",))
    completions = patch_llm(monkeypatch, stream=stream)

    path = "/api/chat/stream" if stream else "/api/chat"
    resp = client.post(
        path,
        json={"q": "你好", "session_id": session_id, "knowledge_bases": ["kb1", "nope"]},
    )

    assert resp.status_code == 404
    assert resp.json()["detail"] == "知识库不存在：nope"
    assert completions.calls == []
    assert stored_messages() == []


def test_knowledge_bases_are_trimmed_and_deduped(monkeypatch):
    session_id = make_session()
    calls = patch_knowledge(monkeypatch, existing=("kb1",), hits_by_base=HITS)
    patch_llm(monkeypatch, stream=False)

    resp = client.post(
        "/api/chat",
        json={
            "q": "怎么退货",
            "session_id": session_id,
            "knowledge_bases": [" kb1 ", "kb1", "  "],
        },
    )

    assert resp.status_code == 200
    assert resp.json()["knowledge"]["bases"] == ["kb1"]
    assert calls["exists"] == ["kb1"]
    assert [item[1] for item in calls["retrieve"]] == ["kb1"]


def test_too_many_knowledge_bases_returns_400_before_llm(monkeypatch):
    session_id = make_session()
    patch_knowledge(monkeypatch, existing=tuple(f"kb{i}" for i in range(6)))
    completions = patch_llm(monkeypatch, stream=False)

    resp = client.post(
        "/api/chat",
        json={
            "q": "你好",
            "session_id": session_id,
            "knowledge_bases": [f"kb{i}" for i in range(6)],
        },
    )

    assert resp.status_code == 400
    assert "最多同时选择 5 个知识库" in resp.json()["detail"]
    assert completions.calls == []
    assert stored_messages() == []


@pytest.mark.parametrize("stream", [False, True])
def test_retrieval_failure_returns_502_without_persisting_user_message(monkeypatch, stream):
    session_id = make_session()
    patch_knowledge(monkeypatch, existing=("kb1",), error=RuntimeError("qdrant down"))
    completions = patch_llm(monkeypatch, stream=stream)

    path = "/api/chat/stream" if stream else "/api/chat"
    resp = client.post(
        path,
        json={"q": "怎么退货", "session_id": session_id, "knowledge_bases": ["kb1"]},
    )

    assert resp.status_code == 502
    assert resp.json()["detail"] == "知识库检索失败，请稍后重试"
    assert completions.calls == []
    assert stored_messages() == []


def test_no_hits_still_answers_with_honest_prompt(monkeypatch):
    session_id = make_session()
    patch_knowledge(monkeypatch, existing=("kb1",), hits_by_base={})
    completions = patch_llm(monkeypatch, stream=False, content="知识库里没有相关资料")

    resp = client.post(
        "/api/chat",
        json={"q": "怎么退货", "session_id": session_id, "knowledge_bases": ["kb1"]},
    )

    assert resp.status_code == 200
    assert resp.json()["knowledge"] == {"bases": ["kb1"], "hits": []}
    system = completions.calls[0]["messages"][0]["content"]
    assert "未检索到与问题相关的资料" in system
    assert "不要编造引用" in system


def test_normalize_bases_trims_dedupes_and_caps():
    assert knowledge_service.normalize_bases([" a ", "a", "", "b", "  "]) == ["a", "b"]
    assert knowledge_service.normalize_bases([]) == []
    with pytest.raises(ValueError, match="最多同时选择 5 个知识库"):
        knowledge_service.normalize_bases([f"kb{i}" for i in range(6)])


def test_retrieve_knowledge_merges_sorts_limits_and_truncates(monkeypatch):
    def fake_retrieve(question, *, top_k=None, collection=None, mode=None):
        assert question == "问题"
        assert top_k == 2
        assert mode == "hybrid"
        return {
            "a": [
                {"text": "  " + "甲" * 2000 + "  ", "source": "", "score": 0.5},
                {"text": "", "source": "blank.md", "score": 0.98},
                {"text": "   ", "source": "blank2.md", "score": 0.97},
            ],
            "b": [{"text": "乙文档", "source": "b.md", "score": 0.8}],
        }[collection]

    monkeypatch.setattr(knowledge_service, "retrieve", fake_retrieve)

    result = knowledge_service.retrieve_knowledge("问题", ["a", "b"], top_k=2)

    assert result["bases"] == ["a", "b"]
    assert [hit["source"] for hit in result["hits"]] == ["b.md", "未知来源"]
    assert result["hits"][0]["score"] == 0.8
    assert result["hits"][1]["base"] == "a"
    assert len(result["hits"][1]["text"]) == knowledge_service.MAX_HIT_CHARS
    assert result["hits"][1]["text"].startswith("甲")


def test_build_knowledge_prompt_respects_context_limit():
    assert knowledge_service.build_knowledge_prompt({"bases": [], "hits": []}) == ""
    empty = knowledge_service.build_knowledge_prompt({"bases": ["kb1"], "hits": []})
    assert "未检索到与问题相关的资料" in empty
    assert "kb1" in empty

    hits = [
        {"base": "kb1", "source": "big.md", "score": 0.9, "text": "甲" * 6000},
        {"base": "kb2", "source": "small.md", "score": 0.8, "text": "乙" * 6000},
    ]
    prompt = knowledge_service.build_knowledge_prompt({"bases": ["kb1", "kb2"], "hits": hits})

    assert "[资料 1] 知识库：kb1；来源：big.md" in prompt
    assert "[资料 2] 知识库：kb2；来源：small.md" in prompt
    assert "…" in prompt
    assert "回答要求" in prompt
    assert len(prompt) < knowledge_service.MAX_CONTEXT_CHARS + 800
