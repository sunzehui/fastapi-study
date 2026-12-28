import json
import unittest
from datetime import date

from sqlmodel import Session, select

from app.agents.pantry.model import PantryItem, PantryPending, create_item
from app.agents.pantry.tools import TOOL_HANDLERS, TOOL_SPECS, build_system_prompt, execute_tool
from support import make_session, reset_db, test_engine


class ReadToolTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.db = Session(test_engine)
        self.addCleanup(self.db.close)

    def test_list_items_returns_stored_rows(self):
        create_item(
            self.db,
            name="鸡蛋",
            quantity="6",
            unit="个",
            category="蛋奶",
            expires_on=date(2026, 12, 30),
        )

        payload = json.loads(execute_tool("pantry_list_items", "{}", self.db))

        self.assertEqual([row["name"] for row in payload], ["鸡蛋"])
        self.assertEqual(payload[0]["quantity"], "6.000")
        self.assertEqual(payload[0]["unit"], "个")
        self.assertEqual(payload[0]["category"], "蛋奶")
        self.assertEqual(payload[0]["expires_on"], "2026-12-30")

    def test_list_items_filters_by_category_and_name(self):
        create_item(self.db, name="鸡蛋", category="蛋奶")
        create_item(self.db, name="西红柿", category="蔬菜")

        by_category = json.loads(
            execute_tool("pantry_list_items", '{"category": "蔬菜"}', self.db)
        )
        by_name = json.loads(
            execute_tool("pantry_list_items", '{"name": "鸡"}', self.db)
        )

        self.assertEqual([row["name"] for row in by_category], ["西红柿"])
        self.assertEqual([row["name"] for row in by_name], ["鸡蛋"])

    def test_list_items_filters_expiring_before(self):
        create_item(self.db, name="牛奶", expires_on=date(2026, 12, 25))
        create_item(self.db, name="大米", expires_on=date(2027, 6, 1))
        create_item(self.db, name="盐")

        payload = json.loads(
            execute_tool("pantry_list_items", '{"expiring_before": "2026-12-31"}', self.db)
        )

        self.assertEqual([row["name"] for row in payload], ["牛奶"])

    def test_get_item_returns_single_row(self):
        item = create_item(self.db, name="鸡蛋")

        payload = json.loads(execute_tool("pantry_get_item", {"item_id": item.id}, self.db))

        self.assertEqual(payload["id"], item.id)
        self.assertEqual(payload["name"], "鸡蛋")

    def test_get_missing_item_returns_error(self):
        payload = json.loads(execute_tool("pantry_get_item", {"item_id": "nope"}, self.db))

        self.assertIn("error", payload)

    def test_unknown_tool_returns_error(self):
        payload = json.loads(execute_tool("pantry_drop_table", "{}", self.db))

        self.assertIn("error", payload)

    def test_malformed_arguments_return_error(self):
        payload = json.loads(execute_tool("pantry_list_items", "not-json", self.db))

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
        return self.db.get(PantryPending, pending_id)

    def pending_payload(self, pending_id):
        return json.loads(self.pending(pending_id).payload)

    def test_create_waits_for_confirmation(self):
        payload = self.run_tool(
            "pantry_create_item",
            {"name": "鸡蛋", "quantity": "6", "unit": "个", "category": "蛋奶"},
        )

        self.assertEqual(payload["status"], "awaiting_confirmation")
        self.assertEqual(self.db.exec(select(PantryItem)).all(), [])
        row = self.pending(payload["pending_id"])
        self.assertEqual(row.action, "create")
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.session_id, self.chat_session_id)
        self.assertIn("鸡蛋", payload["summary"])
        self.assertIn("数量 6.000 个", payload["summary"])
        self.assertIn("分类 蛋奶", payload["summary"])

    def test_create_uses_defaults_and_keeps_expiry(self):
        payload = self.run_tool(
            "pantry_create_item",
            {"name": "牛奶", "expires_on": "2026-12-25"},
        )

        stored = self.pending_payload(payload["pending_id"])
        self.assertEqual(stored["quantity"], "1.000")
        self.assertEqual(stored["unit"], "个")
        self.assertEqual(stored["category"], "其他")
        self.assertEqual(stored["expires_on"], "2026-12-25")
        self.assertIn("过期 2026-12-25", payload["summary"])

    def test_create_rejects_blank_name_and_negative_quantity(self):
        blank = self.run_tool("pantry_create_item", {"name": "  "})
        negative = self.run_tool("pantry_create_item", {"name": "鸡蛋", "quantity": "-1"})
        bad_date = self.run_tool("pantry_create_item", {"name": "鸡蛋", "expires_on": "明天"})

        self.assertIn("error", blank)
        self.assertIn("数量不能为负数", negative["error"])
        self.assertIn("YYYY-MM-DD", bad_date["error"])

    def test_update_waits_without_touching_item(self):
        item = create_item(self.db, name="鸡蛋")

        payload = self.run_tool(
            "pantry_update_item", {"item_id": item.id, "quantity": "2", "remark": "快吃完了"}
        )

        self.assertEqual(payload["status"], "awaiting_confirmation")
        self.db.refresh(item)
        self.assertEqual(str(item.quantity), "1.000")
        self.assertIsNone(item.remark)
        stored = self.pending_payload(payload["pending_id"])
        self.assertEqual(stored["quantity"], "2.000")
        self.assertEqual(stored["remark"], "快吃完了")

    def test_update_unknown_item_returns_error(self):
        payload = self.run_tool("pantry_update_item", {"item_id": "nope", "remark": "x"})

        self.assertIn("error", payload)

    def test_update_without_changes_returns_error(self):
        item = create_item(self.db, name="鸡蛋")

        payload = self.run_tool("pantry_update_item", {"item_id": item.id})

        self.assertIn("error", payload)

    def test_delete_waits_without_removing_item(self):
        item = create_item(self.db, name="鸡蛋")

        payload = self.run_tool("pantry_delete_item", {"item_id": item.id})

        self.assertEqual(payload["status"], "awaiting_confirmation")
        self.assertIsNotNone(self.db.get(PantryItem, item.id))
        self.assertEqual(self.pending(payload["pending_id"]).action, "delete")

    def test_delete_unknown_item_returns_error(self):
        payload = self.run_tool("pantry_delete_item", {"item_id": "nope"})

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

    def test_expires_on_asks_model_to_estimate_when_missing(self):
        for spec in TOOL_SPECS:
            expires_on = spec["function"]["parameters"]["properties"].get("expires_on")
            if expires_on is None:
                continue
            description = expires_on["description"]
            self.assertIn("估算", description)
            self.assertIn("保质期", description)
            self.assertNotIn("没有过期时间就省略", description)


class SystemPromptTest(unittest.TestCase):
    def test_prompt_carries_given_date(self):
        prompt = build_system_prompt(today=date(2026, 12, 2))

        self.assertIn("2026-12-02", prompt)

    def test_prompt_defaults_to_today(self):
        self.assertIn(date.today().isoformat(), build_system_prompt())

    def test_prompt_states_confirmation_is_server_side(self):
        prompt = build_system_prompt()

        self.assertIn("待确认", prompt)
        self.assertIn("pantry_list_items", prompt)

    def test_prompt_asks_model_to_guess_missing_expiry(self):
        prompt = build_system_prompt()

        self.assertIn("估算", prompt)
        self.assertIn("保质期", prompt)


if __name__ == "__main__":
    unittest.main()
