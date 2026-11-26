import unittest

from sqlmodel import Session, select

from app.model.chat import ChatMessage, ChatSession
from app.service.session import append_message, make_title
from support import make_session, reset_db, test_engine


class MakeTitleTest(unittest.TestCase):
    def test_flattens_whitespace(self):
        self.assertEqual(make_title("  你好   世界  "), "你好 世界")

    def test_blank_falls_back_to_default(self):
        self.assertEqual(make_title("   "), "新对话")

    def test_truncates_after_20_chars(self):
        self.assertEqual(make_title("一" * 20), "一" * 20)
        self.assertEqual(make_title("一" * 21), f"{'一' * 20}…")


class AppendMessageTest(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_first_user_message_sets_title_then_assistant_keeps_it(self):
        session_id = make_session()
        with Session(test_engine) as db:
            chat_session = db.get(ChatSession, session_id)
            append_message(db, chat_session, "user", "第一句话")
            append_message(db, chat_session, "assistant", "回答内容")
        with Session(test_engine) as db:
            stored = db.get(ChatSession, session_id)
            self.assertEqual(stored.title, "第一句话")
            self.assertEqual(len(db.exec(select(ChatMessage)).all()), 2)


if __name__ == "__main__":
    unittest.main()