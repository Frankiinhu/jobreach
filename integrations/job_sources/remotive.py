"""Remotive API (pública): remotive.com/api/remote-jobs."""
from __future__ import annotations

from typing import Callable, Iterator, Optional

from integrations.job_sources.base import html_to_text

BASE = "https://remotive.com/api/remote-jobs"


class RemotiveSource:
    name = "remotive"

    def __init__(
        self,
        http,
        queries: list[str],
        limit: int = 50,
        title_filter: Optional[Callable[[str], bool]] = None,
    ):
        self.http = http
        self.queries = queries
        self.limit = limit
        self.title_filter = title_filter or (lambda t: True)

    def fetch(self) -> Iterator[dict]:
        for q in self.queries:
            data = self.http.get_json(BASE, params={"search": q, "limit": self.limit})
            for j in (data or {}).get("jobs", []):
                title = j.get("title", "")
                if not self.title_filter(title):
                    continue
                yield {
                    "title": title,
                    "company": j.get("company_name") or "",
                    "location": j.get("candidate_required_location") or "Remote",
                    "url": j.get("url") or "",
                    "description": html_to_text(j.get("description", "")),
                    "modality": "remota",
                    "posting_status": "ativa na fonte (listada hoje)",
                }
