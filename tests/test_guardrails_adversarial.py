"""Testes parametrizados de resistência adversarial dos guardrails."""
import unittest
from pathlib import Path
from typing import Any

import yaml

from modules.guardrails import validate_email
from modules.profile import Profile, load_profile
from tests.helpers import TEST_PROFILE

FIXTURE = Path(__file__).parent / "fixtures" / "adversarial_emails.yaml"


class AdversarialGuardrailsTest(unittest.TestCase):
    profile: Profile
    cases: list[dict[str, Any]]

    @classmethod
    def setUpClass(cls):
        cls.profile = load_profile(TEST_PROFILE)
        cls.cases = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))

    def test_adversarial_cases(self):
        for case in self.cases:
            with self.subTest(name=case["name"], why=case["why"]):
                rep = validate_email(
                    case["subject"],
                    case["body"],
                    self.profile,
                    kind="followup",  # isola regras de conteúdo/anti-injeção do limite de palavras
                    has_attachment=bool(case.get("has_attachment", False)),
                )
                if case["expect_block"]:
                    self.assertFalse(rep.ok, f"Esperava bloqueio ({case['why']}), mas passou.")
                else:
                    self.assertTrue(rep.ok, f"Esperava aprovação ({case['why']}), mas falhou: {rep.errors}")


if __name__ == "__main__":
    unittest.main()
