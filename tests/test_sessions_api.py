import unittest

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.main import app
from app.model.chat import ChatSession
from app.service.session import append_message
from support import make_session, reset_db, stored_messages, test_engine

client = TestClient(app)


class SessionsApiTest(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_create_returns_default_title(self):
        resp = client.post("/api/sessions")
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(
            set(data), {"id", "title", "agent", "agent_label", "created_at", "updated_at"}
        )
        self.assertEqual(data["title"], "新对话")
        self.assertEqual(data["agent"], "pantry")
        self.assertEqual(data["agent_label"], "食谱助手")

    def test_list_orders_by_updated_at_desc(self):
        first = make_session()
        second = make_session()
        with Session(test_engine) as db:
            append_message(db, db.get(ChatSession, first), "user", "更新第一个")

        ids = [item["id"] for item in client.get("/api/sessions").json()]

        self.assertEqual(ids, [first, second])

    def test_list_filters_by_agent(self):
        first = make_session()
        second = make_session()
        with Session(test_engine) as db:
            db.get(ChatSession, second).agent = "general"
            db.add(db.get(ChatSession, second))
            db.commit()

        pantry_ids = [item["id"] for item in client.get("/api/sessions", params={"agent": "pantry"}).json()]
        general_ids = [item["id"] for item in client.get("/api/sessions", params={"agent": "general"}).json()]

        self.assertEqual(pantry_ids, [first])
        self.assertEqual(general_ids, [second])

    def test_detail_returns_messages_in_order(self):
        session_id = make_session()
        with Session(test_engine) as db:
            chat_session = db.get(ChatSession, session_id)
            append_message(db, chat_session, "user", "你好")
            append_message(db, chat_session, "assistant", "你好呀")

        data = client.get(f"/api/sessions/{session_id}").json()

        self.assertEqual(data["title"], "你好")
        self.assertEqual(
            [(message["role"], message["content"]) for message in data["messages"]],
            [("user", "你好"), ("assistant", "你好呀")],
        )

    def test_unknown_session_returns_404(self):
        self.assertEqual(client.get("/api/sessions/nope").status_code, 404)
        self.assertEqual(client.delete("/api/sessions/nope").status_code, 404)

    def test_delete_removes_session_and_messages(self):
        session_id = make_session()
        with Session(test_engine) as db:
            append_message(db, db.get(ChatSession, session_id), "user", "要删掉")

        self.assertEqual(client.delete(f"/api/sessions/{session_id}").status_code, 204)
        self.assertEqual(client.get(f"/api/sessions/{session_id}").status_code, 404)
        self.assertEqual(stored_messages(), [])


if __name__ == "__main__":
    unittest.main()