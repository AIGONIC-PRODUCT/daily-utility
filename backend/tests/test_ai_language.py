import unittest
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.session import Base
from app.ai import support_reply
from app.schemas import AIChatRequest
from app.support_graph import invoke_support_graph
from langchain_core.messages import AIMessage


class AIChatLanguageTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_chat_language_is_validated_and_defaults_to_english(self):
        self.assertEqual(AIChatRequest(message="Hello").language, "en")
        self.assertEqual(AIChatRequest(message="வணக்கம்", language="ta").language, "ta")
        with self.assertRaises(ValueError):
            AIChatRequest(message="Hello", language="fr")

    def test_unconfigured_assistant_uses_requested_language(self):
        with patch("app.ai.settings.ai_base_url", ""), patch("app.ai.settings.ai_model", ""):
            response = support_reply(self.db, "உதவி வேண்டும்", [], None, "ta")

        self.assertFalse(response["ai_used"])
        self.assertIn("சேவையைத் தேடுதல்", response["reply"])

    def test_configured_assistant_prompt_uses_requested_language(self):
        captured_messages = []

        def complete(messages):
            captured_messages.extend(messages)
            return "உங்கள் முன்பதிவைப் பாருங்கள்."

        with patch("app.ai.settings.ai_base_url", "http://model.test"), \
             patch("app.ai.settings.ai_model", "test-model"), \
             patch("app.ai._completion", side_effect=complete):
            response = support_reply(self.db, "முன்பதிவு எங்கே?", [], None, "ta")

        self.assertTrue(response["ai_used"])
        self.assertIn("Tamil (தமிழ்)", captured_messages[0]["content"])

    def test_langgraph_receives_requested_language(self):
        graph = Mock()
        graph.invoke.return_value = {"messages": [AIMessage(content="வணக்கம்")]}

        with patch("app.support_graph.build_support_graph", return_value=graph):
            response = invoke_support_graph("வணக்கம்", language="ta")

        self.assertEqual(graph.invoke.call_args.args[0]["language"], "ta")
        self.assertEqual(response["reply"], "வணக்கம்")


if __name__ == "__main__":
    unittest.main()
