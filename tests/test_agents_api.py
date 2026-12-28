import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.main import app
from app.model.chat import ChatSession
from app.service import llm
from support import reset_db, test_engine

client = TestClient(app)


class FakeAsyncCompletions:
    def __init__(self):
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)

        async def agen():
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content="ok", tool_calls=None)
                    )
                ]
            )

        return agen()


class FakeAsyncClient:
    def __init__(self, completions):
        self.chat = SimpleNamespace(completions=completions)


class AgentsApiTest(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_lists_builtin_agents(self):
        data = client.get("/api/agents").json()
        self.assertEqual({item["name"] for item in data}, {"pantry", "general"})
        by_name = {item["name"]: item for item in data}
        self.assertEqual(by_name["pantry"]["label"], "食谱助手")
        self.assertEqual(by_name["general"]["label"], "通用助手")
        self.assertEqual(by_name["pantry"]["logo"], "🥕")
        self.assertEqual(by_name["general"]["logo"], "🧭")
        self.assertTrue(all(item["logo"] for item in data))
        self.assertTrue(all(item["description"] for item in data))
        self.assertTrue(all(item["builtin"] for item in data))
        self.assertTrue(all(item["bases"] == [] for item in data))

    def test_create_session_with_agent(self):
        resp = client.post("/api/sessions", json={"agent": "general"})
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["agent"], "general")
        self.assertEqual(data["agent_label"], "通用助手")
        detail = client.get(f"/api/sessions/{data['id']}").json()
        self.assertEqual(detail["agent"], "general")

    def test_create_session_rejects_unknown_agent(self):
        resp = client.post("/api/sessions", json={"agent": "nope"})
        self.assertEqual(resp.status_code, 400)

    def test_general_agent_does_not_send_tools(self):
        session_id = client.post("/api/sessions", json={"agent": "general"}).json()["id"]
        completions = FakeAsyncCompletions()

        with mock.patch.object(llm, "_async_client", FakeAsyncClient(completions)):
            resp = client.post(
                "/api/chat/stream", json={"q": "hi", "session_id": session_id}
            )

        self.assertEqual(resp.status_code, 200)
        first = completions.calls[0]
        self.assertNotIn("tools", first)
        self.assertNotIn("tool_choice", first)
        self.assertEqual(first["messages"][0]["role"], "system")
        self.assertIn("通用", first["messages"][0]["content"])

    def test_assistant_picker_page_renders(self):
        for path in ("/", "/assistants"):
            resp = client.get(path)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("/static/agents-page.js", resp.text)
            self.assertIn("全部助手", resp.text)

    def test_chat_page_shows_selected_agent(self):
        resp = client.get("/chat/general")

        self.assertEqual(resp.status_code, 200)
        self.assertIn('data-agent="general"', resp.text)
        self.assertIn("agent-badge", resp.text)
        self.assertIn("/assistants", resp.text)
        self.assertNotIn("agent-select", resp.text)
        self.assertIn("智囊团", resp.text)

    def test_chat_page_has_no_knowledge_picker(self):
        resp = client.get("/chat/pantry")

        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("kb-toggle", resp.text)
        self.assertNotIn("kb-panel", resp.text)
        self.assertNotIn("knowledge-picker.js", resp.text)

    def test_admin_assistants_page_still_renders(self):
        resp = client.get("/admin/assistants")

        self.assertEqual(resp.status_code, 200)
        self.assertIn("/static/assistants.js", resp.text)

    def test_chat_rejects_unknown_session_agent(self):
        with Session(test_engine) as db:
            row = ChatSession(agent="bogus")
            db.add(row)
            db.commit()
            db.refresh(row)
            session_id = row.id

        resp = client.post("/api/chat", json={"q": "hi", "session_id": session_id})

        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
