import unittest
from types import SimpleNamespace

from bootstrap import build_ai
from integrations.ai.openai_compat import OpenAICompatClient
from tests.helpers import make_settings


class OpenAICompatTests(unittest.TestCase):
    def test_complete_json_and_refine_email(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append((url, headers, json))
            return {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"subject": "Assunto novo", "body": "Corpo refinado"}\n```'
                        }
                    }
                ]
            }

        client = OpenAICompatClient("http://localhost:11434/v1/", "secret", "llama3.1", http_post=fake_post)
        draft = SimpleNamespace(subject="Old", body="Body")
        pair = client.refine_email(draft, {"nome": "Ana"}, {"title": "Estágio", "company": "X"})
        self.assertEqual(pair, ("Assunto novo", "Corpo refinado"))
        self.assertEqual(calls[0][0], "http://localhost:11434/v1/chat/completions")
        self.assertEqual(calls[0][1]["Authorization"], "Bearer secret")
        self.assertEqual(calls[0][2]["model"], "llama3.1")
        self.assertEqual(calls[0][2]["temperature"], 0.4)

    def test_build_ai_selection(self):
        self.assertIsNone(build_ai(make_settings()))
        s = make_settings(AI_PROVIDER="openai_compat", AI_BASE_URL="http://localhost:11434/v1", AI_MODEL="llama3.1")
        ai = build_ai(s)
        self.assertIsInstance(ai, OpenAICompatClient)
        s_none = make_settings(AI_PROVIDER="none", ANTHROPIC_API_KEY="sk-ant-123")
        self.assertIsNone(build_ai(s_none))

    def test_settings_default_anthropic_when_key_present(self):
        s = make_settings(ANTHROPIC_API_KEY="sk-ant-123")
        self.assertEqual(s.ai_provider, "anthropic")


if __name__ == "__main__":
    unittest.main()
