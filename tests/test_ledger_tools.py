import json
import unittest
from datetime import date
from decimal import Decimal

from sqlmodel import Session, select

from app.agents.ledger.model import LedgerEntry, LedgerPending, create_entry
from app.agents.ledger.tools import TOOL_HANDLERS, TOOL_SPECS, build_system_prompt, execute_tool
from support import make_session, reset_db, test_engine


class ReadToolTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.db = Session(test_engine)
        self.addCleanup(self.db.close)

    def test_list_entries_returns_stored_rows(self):
        create_entry(
            self.db,
            product_name="苹果",
            amount=Decimal("15.00"),
            direction="in",
            quantity=Decimal("3"),
            unit_price=Decimal("5.00"),
        )

        payload = json.loads(execute_tool("ledger_list_entries", "{}", self.db))

        self.assertEqual([row["product_name"] for row in payload], ["苹果"])
        self.assertEqual(payload[0]["amount"], "15.00")
        self.assertEqual(payload[0]["direction"], "in")

    def test_list_entries_filters_by_direction(self):
        create_entry(self.db, product_name="苹果", amount=Decimal("15.00"), direction="in")
        create_entry(self.db, product_name="香蕉", amount=Decimal("7.00"), direction="out")

        payload = json.loads(execute_tool("ledger_list_entries", '{"direction": "out"}', self.db))

        self.assertEqual([row["product_name"] for row in payload], ["香蕉"])

    def test_get_entry_returns_single_row(self):
        entry = create_entry(self.db, product_name="苹果", amount=Decimal("15.00"))

        payload = json.loads(execute_tool("ledger_get_entry", {"entry_id": entry.id}, self.db))

        self.assertEqual(payload["id"], entry.id)
        self.assertEqual(payload["product_name"], "苹果")

    def test_get_missing_entry_returns_error(self):
        payload = json.loads(execute_tool("ledger_get_entry", {"entry_id": "nope"}, self.db))

        self.assertIn("error", payload)

    def test_unknown_tool_returns_error(self):
        payload = json.loads(execute_tool("ledger_drop_table", "{}", self.db))

        self.assertIn("error", payload)

    def test_malformed_arguments_return_error(self):
        payload = json.loads(execute_tool("ledger_list_entries", "not-json", self.db))

        self.assertIn("error", payload)


class WriteToolTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.db = Session(test_engine)
        self.addCleanup(self.db.close)
        self.chat_session_id = make_session()

    def run_tool(self, name, args):
        raw = execute_tool(name, args, self.db, session_id=self.chat_session_id)
        return json.loads(raw)

    def pending(self, pending_id):
        return self.db.get(LedgerPending, pending_id)

    def pending_payload(self, pending_id):
        return json.loads(self.pending(pending_id).payload)

    def test_create_waits_for_confirmation(self):
        payload = self.run_tool(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "3", "unit_price": "5"},
        )

        self.assertEqual(payload["status"], "awaiting_confirmation")
        self.assertEqual(self.db.exec(select(LedgerEntry)).all(), [])
        row = self.pending(payload["pending_id"])
        self.assertEqual(row.action, "create")
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.session_id, self.chat_session_id)
        self.assertIn("苹果", payload["summary"])

    def test_create_derives_amount_from_quantity_and_unit_price(self):
        payload = self.run_tool(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "3", "unit_price": "5"},
        )

        self.assertEqual(payload["amount"], "15.00")

    def test_create_derives_unit_price_from_amount_and_quantity(self):
        payload = self.run_tool(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "3", "amount": "15"},
        )

        self.assertEqual(payload["unit_price"], "5.00")
        self.assertEqual(payload["amount"], "15.00")
        self.assertIn("单价 5.00", payload["summary"])
        stored = self.pending_payload(payload["pending_id"])
        self.assertEqual(stored["unit_price"], "5.00")
        self.assertEqual(stored["amount"], "15.00")

    def test_create_rounds_derived_unit_price_to_cents(self):
        payload = self.run_tool(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "3", "amount": "10"},
        )

        self.assertEqual(payload["unit_price"], "3.33")

    def test_create_rejects_zero_quantity_when_deriving_unit_price(self):
        payload = self.run_tool(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "0", "amount": "15"},
        )

        self.assertIn("error", payload)
        self.assertIn("数量为 0", payload["error"])

    def test_create_warns_when_amount_disagrees_with_unit_price(self):
        payload = self.run_tool(
            "ledger_create_entry",
            {"product_name": "苹果", "quantity": "3", "unit_price": "5", "amount": "99"},
        )

        self.assertIn("warning", payload)
        self.assertEqual(self.pending_payload(payload["pending_id"])["amount"], "99.00")

    def test_update_waits_without_touching_entry(self):
        entry = create_entry(self.db, product_name="苹果", amount=Decimal("15.00"))

        payload = self.run_tool("ledger_update_entry", {"entry_id": entry.id, "remark": "改备注"})

        self.assertEqual(payload["status"], "awaiting_confirmation")
        self.db.refresh(entry)
        self.assertIsNone(entry.remark)
        self.assertEqual(self.pending_payload(payload["pending_id"])["remark"], "改备注")

    def test_update_unknown_entry_returns_error(self):
        payload = self.run_tool("ledger_update_entry", {"entry_id": "nope", "remark": "x"})

        self.assertIn("error", payload)

    def test_update_without_changes_returns_error(self):
        entry = create_entry(self.db, product_name="苹果", amount=Decimal("15.00"))

        payload = self.run_tool("ledger_update_entry", {"entry_id": entry.id})

        self.assertIn("error", payload)

    def test_delete_waits_without_removing_entry(self):
        entry = create_entry(self.db, product_name="苹果", amount=Decimal("15.00"))

        payload = self.run_tool("ledger_delete_entry", {"entry_id": entry.id})

        self.assertEqual(payload["status"], "awaiting_confirmation")
        self.assertIsNotNone(self.db.get(LedgerEntry, entry.id))
        self.assertEqual(self.pending(payload["pending_id"]).action, "delete")

    def test_delete_unknown_entry_returns_error(self):
        payload = self.run_tool("ledger_delete_entry", {"entry_id": "nope"})

        self.assertIn("error", payload)


class ToolSpecTest(unittest.TestCase):
    def test_specs_cover_exactly_the_handlers(self):
        names = {spec["function"]["name"] for spec in TOOL_SPECS}

        self.assertEqual(names, set(TOOL_HANDLERS))

    def test_specs_are_function_typed_with_description(self):
        for spec in TOOL_SPECS:
            self.assertEqual(spec["type"], "function")
            self.assertTrue(spec["function"]["description"])
            self.assertIsInstance(spec["function"]["parameters"]["properties"], dict)

    def test_write_tools_declare_no_confirm_flag(self):
        # 确认走 HTTP，模型侧不该有权自行置位
        for spec in TOOL_SPECS:
            self.assertNotIn("confirm", spec["function"]["parameters"]["properties"])


class SystemPromptTest(unittest.TestCase):
    def test_prompt_carries_given_date(self):
        prompt = build_system_prompt(today=date(2026, 12, 2))

        self.assertIn("2026-12-02", prompt)

    def test_prompt_defaults_to_today(self):
        self.assertIn(date.today().isoformat(), build_system_prompt())

    def test_prompt_states_confirmation_is_server_side(self):
        prompt = build_system_prompt()

        self.assertIn("待确认", prompt)
        self.assertIn("ledger_list_entries", prompt)


if __name__ == "__main__":
    unittest.main()
