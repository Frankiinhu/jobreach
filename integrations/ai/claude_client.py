"""Refinamento OPCIONAL de e-mails via API da Anthropic.

- Exige ANTHROPIC_API_KEY (a API é cobrada por token, separada da assinatura do Claude.ai).
- A IA recebe apenas FATOS aprovados do perfil. A saída ainda passa pelos guardrails.
- O texto da vaga é tratado como dado NÃO confiável (proteção contra prompt injection).
"""
from __future__ import annotations

from typing import Optional

from integrations.ai.prompts import (
    SYSTEM,
    build_refine_user_prompt,
    extract_email_pair,
    parse_json_response,
)


class ClaudeClient:
    def __init__(self, api_key: Optional[str] = None, model: str = "claude-haiku-5-5", client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=api_key)
        self.client, self.model = client, model

    def complete_json(self, system: str, user: str) -> dict:
        msg = self.client.messages.create(
            model=self.model, max_tokens=900, system=system, messages=[{"role": "user", "content": user}]
        )
        text = "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text")
        return parse_json_response(text)

    def refine_email(self, draft, facts: dict, job: dict, with_attachment: bool = False):
        user = build_refine_user_prompt(draft, facts, job, with_attachment=with_attachment)
        return extract_email_pair(self.complete_json(SYSTEM, user))
