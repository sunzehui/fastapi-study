import json
import unittest
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.main import app
from app.agents.ledger.model import LedgerEntry, LedgerPending, create_entry
from app.agents.ledger.tools import execute_tool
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
        return client.post(f"/api/ledger/pending/{pending_id}/confirm")

    def status_of(self, pending_id):
        return self.db.get(LedgerPending, pending_id).status

    def test_confirm_create_writes_entry(self):
        queued = self.queue(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "3", "unit_price": "5"},
        )

        resp = self.confirm(queued["pending_id"])

        self.assertEqual(resp.status_code, 200)
        rows = self.db.exec(select(LedgerEntry)).all()
        self.assertEqual([row.product_name for row in rows], ["苹果"])
        self.assertEqual(rows[0].amount, Decimal("15.00"))
        self.assertEqual(rows[0].quantity, Decimal("3.000"))
        self.assertEqual(self.status_of(queued["pending_id"]), "applied")

    def test_confirm_response_reports_booked_entry(self):
        queued = self.queue(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "3", "unit_price": "5"},
        )

        entry = self.confirm(queued["pending_id"]).json()["entry"]

        self.assertEqual(entry["product_name"], "苹果")
        self.assertEqual(entry["quantity"], "3.000")
        self.assertEqual(entry["amount"], "15.00")
        self.assertTrue(entry["id"])

    def test_confirm_appends_assistant_note_to_chat(self):
        queued = self.queue("ledger_create_entry", {"product_name": "苹果", "amount": "15"})

        self.confirm(queued["pending_id"])

        self.assertEqual(
            stored_messages(),
            [(self.chat_session_id, "assistant", f"已确认：{queued['summary']}")],
        )

    def test_confirm_twice_returns_409_without_double_entry(self):
        queued = self.queue("ledger_create_entry", {"product_name": "苹果", "amount": "15"})

        self.confirm(queued["pending_id"])
        resp = self.confirm(queued["pending_id"])

        self.assertEqual(resp.status_code, 409)
        self.assertEqual(len(self.db.exec(select(LedgerEntry)).all()), 1)

    def test_confirm_unknown_pending_returns_404(self):
        resp = self.confirm("nope")

        self.assertEqual(resp.status_code, 404)

    def test_confirm_update_applies_changes(self):
        entry = create_entry(self.db, product_name="苹果", amount=Decimal("15.00"))
        queued = self.queue("ledger_update_entry", {"entry_id": entry.id, "remark": "改备注"})

        self.confirm(queued["pending_id"])

        self.db.refresh(entry)
        self.assertEqual(entry.remark, "改备注")

    def test_confirm_delete_removes_entry(self):
        entry = create_entry(self.db, product_name="苹果", amount=Decimal("15.00"))
        entry_id = entry.id
        queued = self.queue("ledger_delete_entry", {"entry_id": entry_id})

        self.confirm(queued["pending_id"])

        surviving = self.db.exec(
            select(LedgerEntry.id).where(LedgerEntry.id == entry_id)
        ).all()
        self.assertEqual(surviving, [])

    def test_cancel_leaves_ledger_untouched(self):
        queued = self.queue("ledger_create_entry", {"product_name": "苹果", "amount": "15"})

        resp = client.post(f"/api/ledger/pending/{queued['pending_id']}/cancel")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.db.exec(select(LedgerEntry)).all(), [])
        self.assertEqual(self.status_of(queued["pending_id"]), "cancelled")

    def test_cancel_after_confirm_does_not_revert(self):
        queued = self.queue("ledger_create_entry", {"product_name": "苹果", "amount": "15"})
        self.confirm(queued["pending_id"])

        resp = client.post(f"/api/ledger/pending/{queued['pending_id']}/cancel")

        self.assertEqual(resp.status_code, 409)
        self.assertEqual(len(self.db.exec(select(LedgerEntry)).all()), 1)

    def test_confirm_create_preserves_occurred_at_in_postgresql(self):
        queued = self.queue(
            "ledger_create_entry",
            {
                "product_name": "苹果",
                "amount": "15",
                "occurred_at": "2026-12-01T08:30:00+08:00",
            },
        )
        response = self.confirm(queued["pending_id"])
        self.assertEqual(response.status_code, 200)
        entry = self.db.get(LedgerEntry, response.json()["entry"]["id"])
        self.assertEqual(entry.occurred_at.year, 2026)
        self.assertEqual(entry.occurred_at.month, 12)
        self.assertEqual(entry.occurred_at.day, 1)
        self.assertEqual(entry.occurred_at.hour, 0)
        self.assertEqual(entry.occurred_at.minute, 30)


if __name__ == "__main__":
    unittest.main()
