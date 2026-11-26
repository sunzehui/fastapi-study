import json
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletionMessage

from app.main import app
from app.core.config import config
from app.service import llm

client = TestClient(app)


def chunk(text):
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content=text))]
    )


class FakeAsyncCompletions:
    def __init__(self, chunks=None, error=None):
        self.chunks = chunks or []
        self.error = error
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        chunks = self.chunks

        async def agen():
            for item in chunks:
                yield item

        return agen()


class FakeAsyncClient:
    def __init__(self, completions):
        self.chat = SimpleNamespace(
            completions=completions
        )


class FakeSyncCompletions:
    def __init__(self, message=None):
        self.message = message
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=self.message)])


class FakeSyncClient:
    def __init__(self, completions):
        self.chat = SimpleNamespace(completions=completions)


def parse_sse(body: str):
    events = []
    for block in body.split("\n\n"):
        line = block.strip()
        if not line.startswith("data: "):
            continue
        payload = line[len("data: "):]
        events.append(payload if payload == "[DONE]" else json.loads(payload))
    return events


class StreamEndpointTest(unittest.TestCase):
    def setUp(self):
        self._orig_async = getattr(llm, "_async_client", None)
        self._sync_patch = mock.patch.object(
            llm, "_client", FakeSyncClient(FakeSyncCompletions())
        )
        self._sync_patch.start()
        self.addCleanup(self._sync_patch.stop)
        self.addCleanup(self._restore_async)

    def _restore_async(self):
        if self._orig_async is None:
            if hasattr(llm, "_async_client"):
                del llm._async_client
        else:
            llm._async_client = self._orig_async

    def use_async(self, completions):
        llm._async_client = FakeAsyncClient(completions)

    def test_streams_content_events_then_done(self):
        self.use_async(FakeAsyncCompletions([chunk("你"), chunk("好")]))

        resp = client.post("/api/chat/stream", json={"q": "hi"})

        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.headers["content-type"].startswith("text/event-stream"))
        events = parse_sse(resp.text)
        self.assertEqual(events, [{"content": "你"}, {"content": "好"}, "[DONE]"])

    def test_uses_configured_model_and_appends_user_message(self):
        completions = FakeAsyncCompletions([chunk("ok")])
        self.use_async(completions)
        history = [
            {"role": "user", "content": "prev"},
            {"role": "assistant", "content": "ok"},
        ]

        client.post("/api/chat/stream", json={"q": "hi", "messages": history})

        self.assertEqual(completions.kwargs["model"], config.model)
        self.assertTrue(completions.kwargs["stream"])
        self.assertEqual(
            completions.kwargs["messages"],
            [*history, {"role": "user", "content": "hi"}],
        )

    def test_emits_error_event_when_upstream_fails(self):
        self.use_async(FakeAsyncCompletions(error=RuntimeError("boom")))

        resp = client.post("/api/chat/stream", json={"q": "hi"})

        self.assertEqual(resp.status_code, 200)
        events = parse_sse(resp.text)
        self.assertEqual(events, [{"error": "boom"}, "[DONE]"])


class ChatEndpointTest(unittest.TestCase):
    def test_returns_assistant_message(self):
        message = ChatCompletionMessage(role="assistant", content="你好", refusal=None)
        completions = FakeSyncCompletions(message)
        with mock.patch.object(llm, "_client", FakeSyncClient(completions)):
            resp = client.post("/api/chat", json={"q": "hi"})

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["role"], "assistant")
        self.assertEqual(resp.json()["content"], "你好")
        self.assertFalse(completions.kwargs["stream"])

    def test_rejects_empty_message(self):
        resp = client.post("/api/chat", json={"q": ""})

        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()