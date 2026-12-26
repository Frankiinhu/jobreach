"""Cliente de IA compatível com a API OpenAI Chat Completions (Ollama, OpenAI, Gemini)."""
from __future__ import annotations

from typing import Callable, Optional

from integrations.ai.prompts import (
    SYSTEM,
    build_refine_user_prompt,
    extract_email_pair,
    parse_json_response,
)


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str,
        api_key: Optional[str] = None,
        model: str = "llama3.1",
        http_post: Optional[Callable] = None,
        timeout: int = 45,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key or ""
        self.model = model
        self._http_post = http_post
        self.timeout = timeout

    def _post(self, url: str, headers: dict, payload: dict) -> dict:
        if self._http_post is not None:
            return self._http_post(url, headers=headers, json=payload, timeout=self.timeout)
        import requests

        resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def complete_json(self, system: str, user: str) -> dict:
        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.4,
        }
        data = self._post(url, headers, payload)
        choices = data.get("choices") or []
        content = ((choices[0].get("message") or {}).get("content") or "") if choices else ""
        return parse_json_response(content)

    def refine_email(self, draft, facts: dict, job: dict, with_attachment: bool = False):
        user = build_refine_user_prompt(draft, facts, job, with_attachment=with_attachment)
        data = self.complete_json(SYSTEM, user)
        return extract_email_pair(data)
