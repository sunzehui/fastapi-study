import json
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletionMessage

from app.main import app
from app.core.config import config
from app.service import llm
from support import make_session, reset_db, stored_messages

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
        reset_db()
        self.session_id = make_session()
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

        resp = client.post(
            "/api/chat/stream",
            json={"q": "hi", "session_id": self.session_id},
        )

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

        client.post(
            "/api/chat/stream",
            json={"q": "hi", "messages": history, "session_id": self.session_id},
        )

        self.assertEqual(completions.kwargs["model"], config.model)
        self.assertTrue(completions.kwargs["stream"])
        self.assertEqual(
            completions.kwargs["messages"],
            [*history, {"role": "user", "content": "hi"}],
        )

    def test_emits_error_event_when_upstream_fails(self):
        self.use_async(FakeAsyncCompletions(error=RuntimeError("boom")))

        resp = client.post(
            "/api/chat/stream",
            json={"q": "hi", "session_id": self.session_id},
        )

        self.assertEqual(resp.status_code, 200)
        events = parse_sse(resp.text)
        self.assertEqual(events, [{"error": "boom"}, "[DONE]"])

    def test_persists_user_and_assistant_messages(self):
        self.use_async(FakeAsyncCompletions([chunk("你"), chunk("好")]))

        client.post(
            "/api/chat/stream",
            json={"q": "hi", "session_id": self.session_id},
        )

        self.assertEqual(
            stored_messages(),
            [
                (self.session_id, "user", "hi"),
                (self.session_id, "assistant", "你好"),
            ],
        )

    def test_persists_only_user_message_when_upstream_fails(self):
        self.use_async(FakeAsyncCompletions(error=RuntimeError("boom")))

        client.post(
            "/api/chat/stream",
            json={"q": "hi", "session_id": self.session_id},
        )

        self.assertEqual(stored_messages(), [(self.session_id, "user", "hi")])


class ChatEndpointTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.session_id = make_session()

    def test_returns_assistant_message(self):
        message = ChatCompletionMessage(role="assistant", content="你好", refusal=None)
        completions = FakeSyncCompletions(message)
        with mock.patch.object(llm, "_client", FakeSyncClient(completions)):
            resp = client.post(
                "/api/chat",
                json={"q": "hi", "session_id": self.session_id},
            )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["role"], "assistant")
        self.assertEqual(resp.json()["content"], "你好")
        self.assertFalse(completions.kwargs["stream"])

    def test_persists_user_and_assistant_messages(self):
        message = ChatCompletionMessage(role="assistant", content="你好", refusal=None)
        with mock.patch.object(llm, "_client", FakeSyncClient(FakeSyncCompletions(message))):
            client.post(
                "/api/chat",
                json={"q": "hi", "session_id": self.session_id},
            )

        self.assertEqual(
            stored_messages(),
            [
                (self.session_id, "user", "hi"),
                (self.session_id, "assistant", "你好"),
            ],
        )

    def test_rejects_empty_message(self):
        resp = client.post(
            "/api/chat",
            json={"q": "", "session_id": self.session_id},
        )

        self.assertEqual(resp.status_code, 400)
        self.assertEqual(stored_messages(), [])

    def test_unknown_session_returns_404_without_calling_llm(self):
        completions = FakeSyncCompletions(
            ChatCompletionMessage(role="assistant", content="不该被调用", refusal=None)
        )
        with mock.patch.object(llm, "_client", FakeSyncClient(completions)):
            resp = client.post(
                "/api/chat",
                json={"q": "hi", "session_id": "missing"},
            )

        self.assertEqual(resp.status_code, 404)
        self.assertIsNone(completions.kwargs)
        self.assertEqual(stored_messages(), [])


if __name__ == "__main__":
    unittest.main()