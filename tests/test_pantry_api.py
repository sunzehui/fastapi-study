import json
import unittest

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.main import app
from app.agents.pantry.model import PantryItem, PantryPending, create_item
from app.agents.pantry.tools import execute_tool
from support import make_session, reset_db, stored_messages, test_engine

client = TestClient(app)


class PendingConfirmationTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.db = Session(test_engine)
        self.addCleanup(self.db.close)
        self.chat_session_id = make_session()

    def queue(self, name, args):
        raw = execute_tool(name, args, self.db, session_id=self.chat_session_id)
        return json.loads(raw)

    def confirm(self, pending_id):
        return client.post(f"/api/pantry/pending/{pending_id}/confirm")

    def status_of(self, pending_id):
        return self.db.get(PantryPending, pending_id).status

    def test_confirm_create_writes_item(self):
        queued = self.queue(
            "pantry_create_item",
            {"name": "鸡蛋", "quantity": "6", "unit": "个", "category": "蛋奶"},
        )

        resp = self.confirm(queued["pending_id"])

        self.assertEqual(resp.status_code, 200)
        rows = self.db.exec(select(PantryItem)).all()
        self.assertEqual([row.name for row in rows], ["鸡蛋"])
        self.assertEqual(str(rows[0].quantity), "6.000")
        self.assertEqual(rows[0].unit, "个")
        self.assertEqual(self.status_of(queued["pending_id"]), "applied")

    def test_confirm_response_reports_saved_item(self):
        queued = self.queue(
            "pantry_create_item",
            {"name": "牛奶", "quantity": "2", "unit": "瓶", "expires_on": "2026-12-25"},
        )

        item = self.confirm(queued["pending_id"]).json()["item"]

        self.assertEqual(item["name"], "牛奶")
        self.assertEqual(item["quantity"], "2.000")
        self.assertEqual(item["unit"], "瓶")
        self.assertEqual(item["expires_on"], "2026-12-25")
        self.assertTrue(item["id"])

    def test_confirm_appends_assistant_note_to_chat(self):
        queued = self.queue("pantry_create_item", {"name": "鸡蛋"})

        self.confirm(queued["pending_id"])

        self.assertEqual(
            stored_messages(),
            [(self.chat_session_id, "assistant", f"已确认：{queued['summary']}")],
        )

    def test_confirm_twice_returns_409_without_double_entry(self):
        queued = self.queue("pantry_create_item", {"name": "鸡蛋"})

        self.confirm(queued["pending_id"])
        resp = self.confirm(queued["pending_id"])

        self.assertEqual(resp.status_code, 409)
        self.assertEqual(len(self.db.exec(select(PantryItem)).all()), 1)

    def test_confirm_unknown_pending_returns_404(self):
        resp = self.confirm("nope")

        self.assertEqual(resp.status_code, 404)

    def test_confirm_update_applies_changes(self):
        item = create_item(self.db, name="鸡蛋")
        queued = self.queue("pantry_update_item", {"item_id": item.id, "remark": "改备注"})

        self.confirm(queued["pending_id"])

        self.db.refresh(item)
        self.assertEqual(item.remark, "改备注")

    def test_confirm_delete_removes_item(self):
        item = create_item(self.db, name="鸡蛋")
        item_id = item.id
        queued = self.queue("pantry_delete_item", {"item_id": item_id})

        self.confirm(queued["pending_id"])

        surviving = self.db.exec(
            select(PantryItem.id).where(PantryItem.id == item_id)
        ).all()
        self.assertEqual(surviving, [])

    def test_cancel_leaves_pantry_untouched(self):
        queued = self.queue("pantry_create_item", {"name": "鸡蛋"})

        resp = client.post(f"/api/pantry/pending/{queued['pending_id']}/cancel")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.db.exec(select(PantryItem)).all(), [])
        self.assertEqual(self.status_of(queued["pending_id"]), "cancelled")

    def test_cancel_after_confirm_does_not_revert(self):
        queued = self.queue("pantry_create_item", {"name": "鸡蛋"})
        self.confirm(queued["pending_id"])

        resp = client.post(f"/api/pantry/pending/{queued['pending_id']}/cancel")

        self.assertEqual(resp.status_code, 409)
        self.assertEqual(len(self.db.exec(select(PantryItem)).all()), 1)


if __name__ == "__main__":
    unittest.main()
