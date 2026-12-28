"""Greenhouse Job Board API (pública, sem autenticação): boards-api.greenhouse.io."""
from __future__ import annotations

from typing import Iterator

from integrations.job_sources.base import BoardJobSource, html_to_text

BASE = "https://boards-api.greenhouse.io/v1/boards"


class GreenhouseSource(BoardJobSource):
    name = "greenhouse"

    def fetch(self) -> Iterator[dict]:
        for b in self.boards:
            token = b["token"]
            data = self.http.get_json(f"{BASE}/{token}/jobs")
            for j in data.get("jobs", []):
                title = j.get("title", "")
                if not self.title_filter(title):
                    continue
                # a descrição completa exige uma chamada por vaga; só fazemos para as relevantes
                detail = self.http.get_json(f"{BASE}/{token}/jobs/{j['id']}")
                yield {
                    "title": title, "company": b.get("name", token),
                    "location": (j.get("location") or {}).get("name", ""),
                    "url": j.get("absolute_url", ""),
                    "description": html_to_text(detail.get("content", "")),
                    "posted_at": j.get("updated_at"), "posting_status": "ativa na fonte (listada hoje)",
                }
