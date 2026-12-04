import json
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletionMessage
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from sqlmodel import Session, select

from app.main import app
from app.core.config import config
from app.agents.ledger.model import LedgerEntry, LedgerPending
from app.service import llm
from app.agents.ledger.tools import TOOL_SPECS
from support import make_session, reset_db, stored_messages, test_engine

client = TestClient(app)


def chunk(text=None, tool_calls=None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=tool_calls))
        ]
    )


def tool_chunk(index, call_id=None, name=None, arguments=None):
    fragment = SimpleNamespace(
        index=index,
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )
    return chunk(tool_calls=[fragment])


def tool_round(name, arguments, call_id="c1"):
    """把 arguments 拆成两片，验证分片拼接是否正确"""
    head, tail = json.dumps(arguments, ensure_ascii=False)[:8], json.dumps(arguments, ensure_ascii=False)[8:]
    return [
        tool_chunk(0, call_id=call_id, name=name, arguments=head),
        tool_chunk(0, arguments=tail),
    ]


class FakeAsyncCompletions:
    def __init__(self, chunks=None, error=None, rounds=None):
        self.rounds = list(rounds) if rounds else [chunks or []]
        self.error = error
        self.kwargs = None
        self.calls = []

    async def create(self, **kwargs):
        self.kwargs = kwargs
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        chunks = self.rounds.pop(0) if len(self.rounds) > 1 else self.rounds[0]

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
    def __init__(self, message=None, replies=None):
        self.replies = list(replies) if replies else [message]
        self.message = message
        self.kwargs = None
        self.calls = []

    def create(self, **kwargs):
        self.kwargs = kwargs
        self.calls.append(kwargs)
        message = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeSyncClient:
    def __init__(self, completions):
        self.chat = SimpleNamespace(completions=completions)


def tool_call(call_id, name, arguments):
    return ChatCompletionMessageToolCall(
        id=call_id,
        type="function",
        function=Function(name=name, arguments=json.dumps(arguments, ensure_ascii=False)),
    )


def assistant_tools(*calls, content=None):
    return ChatCompletionMessage(
        role="assistant",
        content=content,
        refusal=None,
        tool_calls=list(calls),
    )


def assistant_text(text):
    return ChatCompletionMessage(role="assistant", content=text, refusal=None)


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
        sent = completions.kwargs["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user", "assistant", "user"])
        self.assertEqual(sent[-1], {"role": "user", "content": "hi"})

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

    def ledger_rows(self):
        with Session(test_engine) as db:
            return db.exec(select(LedgerEntry)).all()

    def pending_rows(self):
        with Session(test_engine) as db:
            return db.exec(select(LedgerPending)).all()

    def test_sends_tool_specs_and_system_prompt(self):
        completions = FakeAsyncCompletions([chunk("好")])
        self.use_async(completions)

        client.post("/api/chat/stream", json={"q": "hi", "session_id": self.session_id})

        first = completions.calls[0]
        self.assertEqual(first["tools"], TOOL_SPECS)
        self.assertEqual(first["tool_choice"], "auto")
        self.assertEqual(first["messages"][0]["role"], "system")
        self.assertIn(date.today().isoformat(), first["messages"][0]["content"])

    def test_streams_tool_round_then_final_answer(self):
        completions = FakeAsyncCompletions(
            rounds=[
                tool_round("ledger_list_entries", {}),
                [chunk("你"), chunk("好")],
            ]
        )
        self.use_async(completions)

        resp = client.post(
            "/api/chat/stream", json={"q": "我都记了啥", "session_id": self.session_id}
        )

        events = parse_sse(resp.text)
        self.assertEqual(
            events[0]["tools"],
            [
                {
                    "id": "c1",
                    "name": "ledger_list_entries",
                    "arguments": "{}",
                    "result": "[]",
                }
            ],
        )
        self.assertEqual(events[1:], [{"content": "你"}, {"content": "好"}, "[DONE]"])
        second = completions.calls[1]["messages"]
        self.assertEqual([m["role"] for m in second][-2:], ["assistant", "tool"])
        self.assertEqual(second[-2]["tool_calls"][0]["function"]["name"], "ledger_list_entries")
        self.assertEqual(second[-2]["tool_calls"][0]["function"]["arguments"], "{}")
        self.assertEqual(second[-1]["tool_call_id"], "c1")
        self.assertEqual(second[-1]["content"], "[]")

    def test_emits_tool_call_event_with_result(self):
        completions = FakeAsyncCompletions(
            rounds=[
                tool_round("ledger_list_entries", {"product_name": "苹果"}),
                [chunk("没找到")],
            ]
        )
        self.use_async(completions)

        resp = client.post(
            "/api/chat/stream", json={"q": "苹果记了啥", "session_id": self.session_id}
        )

        events = parse_sse(resp.text)
        self.assertEqual(
            events[0],
            {
                "tools": [
                    {
                        "id": "c1",
                        "name": "ledger_list_entries",
                        "arguments": json.dumps({"product_name": "苹果"}, ensure_ascii=False),
                        "result": "[]",
                    }
                ]
            },
        )
        self.assertEqual(events[1:], [{"content": "没找到"}, "[DONE]"])

    def test_write_tool_emits_pending_event_without_writing(self):
        completions = FakeAsyncCompletions(
            rounds=[
                tool_round(
                    "ledger_create_entry",
                    {"product_name": "苹果", "quantity": 3, "unit_price": 5},
                ),
                [chunk("等你确认")],
            ]
        )
        self.use_async(completions)

        resp = client.post(
            "/api/chat/stream", json={"q": "记一笔进货苹果", "session_id": self.session_id}
        )

        events = parse_sse(resp.text)
        self.assertEqual(events[0]["tools"][0]["name"], "ledger_create_entry")
        self.assertEqual(events[1]["pending"]["summary"], self.pending_rows()[0].summary)
        self.assertEqual(events[2:], [{"content": "等你确认"}, "[DONE]"])
        self.assertEqual(self.ledger_rows(), [])
        self.assertEqual(len(self.pending_rows()), 1)

    def test_persists_final_answer_after_tool_round(self):
        completions = FakeAsyncCompletions(
            rounds=[
                tool_round("ledger_create_entry", {"product_name": "苹果", "amount": 15}),
                [chunk("已生成")],
            ]
        )
        self.use_async(completions)

        client.post(
            "/api/chat/stream", json={"q": "记一笔", "session_id": self.session_id}
        )

        self.assertEqual(
            stored_messages(),
            [
                (self.session_id, "user", "记一笔"),
                (self.session_id, "assistant", "已生成"),
            ],
        )

    def test_tool_rounds_are_capped(self):
        completions = FakeAsyncCompletions(
            rounds=[tool_round("ledger_list_entries", {}, call_id=f"c{i}") for i in range(10)]
        )
        self.use_async(completions)

        client.post(
            "/api/chat/stream", json={"q": "我都记了啥", "session_id": self.session_id}
        )

        self.assertIn("tools", completions.calls[0])
        self.assertLess(len(completions.calls), 8)
        self.assertNotIn("tools", completions.calls[-1])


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


class LedgerToolChatTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.session_id = make_session()
        self.db = Session(test_engine)
        self.addCleanup(self.db.close)

    def ask(self, replies, q="记一笔进货苹果15元"):
        completions = FakeSyncCompletions(replies=replies)
        with mock.patch.object(llm, "_client", FakeSyncClient(completions)):
            resp = client.post("/api/chat", json={"q": q, "session_id": self.session_id})
        return resp, completions

    def test_sends_ledger_tool_specs(self):
        _, completions = self.ask([assistant_text("好的")])

        self.assertEqual(completions.calls[0]["tools"], TOOL_SPECS)
        self.assertEqual(completions.calls[0]["tool_choice"], "auto")

    def test_system_prompt_is_first_message(self):
        _, completions = self.ask([assistant_text("好的")])

        first = completions.calls[0]["messages"][0]
        self.assertEqual(first["role"], "system")
        self.assertIn(date.today().isoformat(), first["content"])

    def test_feeds_tool_result_back_and_answers(self):
        replies = [
            assistant_tools(tool_call("c1", "ledger_list_entries", {})),
            assistant_text("账上有一笔苹果"),
        ]

        resp, completions = self.ask(replies, q="我都记了些什么")

        self.assertEqual(resp.json()["content"], "账上有一笔苹果")
        second = completions.calls[1]["messages"]
        self.assertEqual([m["role"] for m in second][-2:], ["assistant", "tool"])
        self.assertEqual(second[-1]["tool_call_id"], "c1")
        self.assertEqual(second[-2]["tool_calls"][0]["id"], "c1")

    def test_write_tool_queues_pending_instead_of_writing(self):
        replies = [
            assistant_tools(
                tool_call(
                    "c1",
                    "ledger_create_entry",
                    {"product_name": "苹果", "quantity": 3, "unit_price": 5},
                )
            ),
            assistant_text("已生成待确认记录，请在页面点确认"),
        ]

        resp, _ = self.ask(replies)

        self.assertEqual(self.db.exec(select(LedgerEntry)).all(), [])
        queued = self.db.exec(select(LedgerPending)).all()
        self.assertEqual(len(queued), 1)
        self.assertEqual(resp.json()["pending"][0]["summary"], queued[0].summary)

    def test_persists_only_user_and_final_answer(self):
        replies = [
            assistant_tools(
                tool_call("c1", "ledger_create_entry", {"product_name": "苹果", "amount": 15})
            ),
            assistant_text("已生成待确认记录"),
        ]

        self.ask(replies)

        self.assertEqual(
            stored_messages(),
            [
                (self.session_id, "user", "记一笔进货苹果15元"),
                (self.session_id, "assistant", "已生成待确认记录"),
            ],
        )

    def test_tool_rounds_are_capped(self):
        replies = [assistant_tools(tool_call("c1", "ledger_list_entries", {}))] * 10

        _, completions = self.ask(replies)

        self.assertEqual(len(completions.calls), 7)
        self.assertNotIn("tools", completions.calls[-1])


if __name__ == "__main__":
    unittest.main()