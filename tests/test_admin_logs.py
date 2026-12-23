import json
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletionMessage
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from sqlmodel import Session, select

from app.core.config import config
from app.main import app
from app.model import llm_log as crud
from app.model.llm_log import LlmCallLog, LlmToolCall
from app.service import llm
from support import make_session, reset_db, test_engine

client = TestClient(app, raise_server_exceptions=False)


def usage(prompt, completion, total):
    return SimpleNamespace(
        prompt_tokens=prompt, completion_tokens=completion, total_tokens=total
    )


def sync_response(message, usage_=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage_)


class FakeSyncCompletions:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class FailingSyncCompletions:
    def create(self, **kwargs):
        raise RuntimeError("boom")


class FakeSyncClient:
    def __init__(self, completions):
        self.chat = SimpleNamespace(completions=completions)


def chunk(text=None, tool_calls=None):
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=tool_calls))]
    )


def usage_chunk(prompt, completion, total):
    return SimpleNamespace(choices=[], usage=usage(prompt, completion, total))


def tool_chunk(index, call_id=None, name=None, arguments=None):
    fragment = SimpleNamespace(
        index=index,
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )
    return chunk(tool_calls=[fragment])


def tool_round(name, arguments, call_id="c1"):
    payload = json.dumps(arguments, ensure_ascii=False)
    head, tail = payload[:8], payload[8:]
    return [
        tool_chunk(0, call_id=call_id, name=name, arguments=head),
        tool_chunk(0, arguments=tail),
    ]


class FakeAsyncCompletions:
    def __init__(self, chunks=None, error=None, rounds=None):
        self.rounds = list(rounds) if rounds else [chunks or []]
        self.error = error

    async def create(self, **kwargs):
        if self.error:
            raise self.error
        chunks = self.rounds.pop(0) if len(self.rounds) > 1 else self.rounds[0]

        async def agen():
            for item in chunks:
                yield item

        return agen()


class FakeAsyncClient:
    def __init__(self, completions):
        self.chat = SimpleNamespace(completions=completions)


def tool_call(call_id, name, arguments):
    return ChatCompletionMessageToolCall(
        id=call_id,
        type="function",
        function=Function(name=name, arguments=json.dumps(arguments, ensure_ascii=False)),
    )


def assistant_tools(*calls, content=None):
    return ChatCompletionMessage(role="assistant", content=content, refusal=None, tool_calls=list(calls))


def assistant_text(text):
    return ChatCompletionMessage(role="assistant", content=text, refusal=None)


def get_logs():
    with Session(test_engine) as db:
        rows = db.exec(select(LlmCallLog).order_by(LlmCallLog.id)).all()
        return [
            {
                "id": row.id,
                "turn_id": row.turn_id,
                "session_id": row.session_id,
                "endpoint": row.endpoint,
                "round": row.round,
                "model": row.model,
                "status": row.status,
                "error": row.error,
                "total_tokens": row.total_tokens,
                "duration_ms": row.duration_ms,
                "request_messages": row.request_messages,
            }
            for row in rows
        ]


def get_tools(log_id):
    with Session(test_engine) as db:
        rows = db.exec(
            select(LlmToolCall)
            .where(LlmToolCall.log_id == log_id)
            .order_by(LlmToolCall.id)
        ).all()
        return [
            {
                "tool_call_id": row.tool_call_id,
                "name": row.name,
                "arguments": row.arguments,
                "result": row.result,
                "status": row.status,
                "duration_ms": row.duration_ms,
            }
            for row in rows
        ]


class SyncLoggingTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.session_id = make_session()

    def use(self, completions):
        patcher = mock.patch.object(llm, "_client", FakeSyncClient(completions))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_records_call_and_tool_detail(self):
        self.use(
            FakeSyncCompletions(
                [
                    sync_response(
                        assistant_tools(tool_call("c1", "ledger_list_entries", {})),
                        usage(10, 5, 15),
                    ),
                    sync_response(assistant_text("账上是空的"), usage(8, 3, 11)),
                ]
            )
        )

        resp = client.post(
            "/api/chat", json={"q": "我都记了啥", "session_id": self.session_id}
        )

        self.assertEqual(resp.status_code, 200)
        rows = get_logs()
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["round"] for row in rows], [0, 1])
        self.assertTrue(all(row["endpoint"] == "chat" for row in rows))
        self.assertEqual(rows[0]["turn_id"], rows[1]["turn_id"])
        self.assertEqual(rows[0]["model"], config.model)
        self.assertEqual(rows[0]["status"], "success")
        self.assertEqual(rows[0]["total_tokens"], 15)
        self.assertEqual(rows[1]["total_tokens"], 11)

        tools = get_tools(rows[0]["id"])
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["name"], "ledger_list_entries")
        self.assertEqual(tools[0]["arguments"], "{}")
        self.assertEqual(tools[0]["result"], "[]")
        self.assertEqual(tools[0]["status"], "success")
        self.assertIsNotNone(tools[0]["duration_ms"])

        second = json.loads(rows[1]["request_messages"])
        self.assertEqual(second[-1]["role"], "tool")

    def test_records_error_status(self):
        self.use(FailingSyncCompletions())

        resp = client.post("/api/chat", json={"q": "hi", "session_id": self.session_id})

        self.assertEqual(resp.status_code, 500)
        rows = get_logs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "error")
        self.assertIn("boom", rows[0]["error"])

    def test_turn_id_differs_between_requests(self):
        self.use(FakeSyncCompletions([sync_response(assistant_text("a"))]))

        client.post("/api/chat", json={"q": "one", "session_id": self.session_id})
        client.post("/api/chat", json={"q": "two", "session_id": self.session_id})

        rows = get_logs()
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["turn_id"], rows[1]["turn_id"])


class StreamLoggingTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.session_id = make_session()
        self._original = getattr(llm, "_async_client", None)

        def restore():
            if self._original is None:
                if hasattr(llm, "_async_client"):
                    del llm._async_client
            else:
                llm._async_client = self._original

        self.addCleanup(restore)

    def use(self, completions):
        llm._async_client = FakeAsyncClient(completions)

    def test_records_stream_rounds_with_tool_detail(self):
        self.use(
            FakeAsyncCompletions(
                rounds=[
                    tool_round("ledger_list_entries", {}),
                    [chunk("好"), usage_chunk(7, 2, 9)],
                ]
            )
        )

        resp = client.post(
            "/api/chat/stream", json={"q": "我都记了啥", "session_id": self.session_id}
        )

        self.assertEqual(resp.status_code, 200)
        rows = get_logs()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["endpoint"] == "stream" for row in rows))
        self.assertEqual([row["round"] for row in rows], [0, 1])
        self.assertEqual(rows[1]["total_tokens"], 9)

        tools = get_tools(rows[0]["id"])
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["name"], "ledger_list_entries")
        self.assertEqual(tools[0]["result"], "[]")
        self.assertEqual(tools[0]["status"], "success")

    def test_records_error_when_upstream_fails(self):
        self.use(FakeAsyncCompletions(error=RuntimeError("boom")))

        resp = client.post(
            "/api/chat/stream", json={"q": "hi", "session_id": self.session_id}
        )

        self.assertEqual(resp.status_code, 200)
        rows = get_logs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "error")
        self.assertIn("boom", rows[0]["error"])


def seed_log(**overrides):
    values = {
        "turn_id": "turn",
        "session_id": "s1",
        "endpoint": "chat",
        "round": 0,
        "model": "model-a",
        "request_messages": json.dumps([{"role": "user", "content": "hi"}]),
        "response_content": "yo",
        "status": "success",
        "duration_ms": 5,
        "total_tokens": 9,
    }
    values.update(overrides)
    with Session(test_engine) as db:
        log = crud.create_call_log(db, **values)
        return log.id


class AdminListTest(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_list_returns_items_total_and_tool_count(self):
        with_tool = seed_log(turn_id="t1")
        seed_log(turn_id="t2")
        with Session(test_engine) as db:
            crud.create_call_log(
                db,
                turn_id="t1",
                session_id="s1",
                endpoint="chat",
                round=0,
                model="model-a",
                request_messages="[]",
                tool_calls=[
                    {"id": "c1", "type": "function", "function": {"name": "x", "arguments": "{}"}}
                ],
            )

        resp = client.get("/api/admin/llm-logs")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["total"], 3)
        self.assertEqual([item["id"] for item in body["items"]], [3, 2, 1])
        by_id = {item["id"]: item for item in body["items"]}
        self.assertEqual(by_id[3]["tool_count"], 1)
        self.assertEqual(by_id[with_tool]["tool_count"], 0)

    def test_filters_by_session_status_and_model(self):
        seed_log(session_id="s1", status="success", model="model-a")
        seed_log(session_id="s2", status="error", model="model-b")

        by_session = client.get("/api/admin/llm-logs", params={"session_id": "s2"}).json()
        self.assertEqual(by_session["total"], 1)
        self.assertEqual(by_session["items"][0]["session_id"], "s2")

        by_status = client.get("/api/admin/llm-logs", params={"status": "error"}).json()
        self.assertEqual(by_status["total"], 1)
        self.assertEqual(by_status["items"][0]["status"], "error")

        by_model = client.get("/api/admin/llm-logs", params={"model": "model-b"}).json()
        self.assertEqual(by_model["total"], 1)
        self.assertEqual(by_model["items"][0]["model"], "model-b")

    def test_paginates(self):
        for index in range(3):
            seed_log(turn_id=f"t{index}")

        body = client.get("/api/admin/llm-logs", params={"limit": 1, "offset": 1}).json()

        self.assertEqual(body["total"], 3)
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["id"], 2)

    def test_filters_by_created_at_in_postgresql(self):
        old_id = seed_log(turn_id="old", created_at=datetime(2026, 12, 1, tzinfo=UTC))
        new_id = seed_log(turn_id="new", created_at=datetime(2026, 12, 2, tzinfo=UTC))
        response = client.get(
            "/api/admin/llm-logs",
            params={"start": "2026-12-02T00:00:00", "end": "2026-12-02T23:59:59"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total"], 1)
        ids = [item["id"] for item in body["items"]]
        self.assertEqual(ids, [new_id])
        self.assertNotIn(old_id, ids)

    def test_created_at_filter_boundaries_single_bounds_and_offset(self):
        first_id = seed_log(
            turn_id="first", created_at=datetime(2026, 12, 2, 0, 0, tzinfo=UTC)
        )
        second_id = seed_log(
            turn_id="second", created_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
        )

        start_only = client.get(
            "/api/admin/llm-logs", params={"start": "2026-12-02T10:00:00"}
        ).json()
        self.assertEqual(start_only["total"], 1)
        self.assertEqual([item["id"] for item in start_only["items"]], [second_id])

        end_only = client.get(
            "/api/admin/llm-logs", params={"end": "2026-12-02T00:00:00"}
        ).json()
        self.assertEqual(end_only["total"], 1)
        self.assertEqual([item["id"] for item in end_only["items"]], [first_id])

        offset = client.get(
            "/api/admin/llm-logs",
            params={
                "start": "2026-12-02T08:00:00+08:00",
                "end": "2026-12-02T10:00:00+08:00",
            },
        ).json()
        self.assertEqual(offset["total"], 1)
        self.assertEqual([item["id"] for item in offset["items"]], [first_id])


class AdminDetailTest(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_detail_parses_messages_and_tools(self):
        log_id = seed_log(
            turn_id="detail",
            tool_calls=[
                {"id": "c1", "type": "function", "function": {"name": "x", "arguments": "{}"}}
            ],
        )
        with Session(test_engine) as db:
            crud.finish_tool(db, log_id, "c1", result="[]", status="success", duration_ms=3)

        resp = client.get(f"/api/admin/llm-logs/{log_id}")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIsInstance(body["request_messages"], list)
        self.assertEqual(body["request_messages"][0]["role"], "user")
        self.assertEqual(len(body["tools"]), 1)
        self.assertEqual(body["tools"][0]["name"], "x")
        self.assertEqual(body["tools"][0]["result"], "[]")

    def test_detail_unknown_returns_404(self):
        resp = client.get("/api/admin/llm-logs/999999")
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
