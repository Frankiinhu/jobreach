"""Ashby Posting API (pública): api.ashbyhq.com/posting-api/job-board/{token}."""
from __future__ import annotations

from typing import Iterator

from integrations.job_sources.base import BoardJobSource, html_to_text, normalize_workplace

BASE = "https://api.ashbyhq.com/posting-api/job-board"


class AshbySource(BoardJobSource):
    name = "ashby"

    def fetch(self) -> Iterator[dict]:
        for b in self.boards:
            token = b["token"]
            data = self.http.get_json(f"{BASE}/{token}")
            for j in (data or {}).get("jobs", []):
                title = j.get("title", "")
                if not self.title_filter(title):
                    continue
                modality = normalize_workplace(j.get("workplaceType"))
                if not modality and j.get("isRemote"):
                    modality = "remota"
                desc = j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", ""))
                yield {
                    "title": title,
                    "company": b.get("name", token),
                    "location": j.get("location") or "",
                    "url": j.get("jobUrl") or "",
                    "description": desc,
                    "modality": modality,
                    "posting_status": "ativa na fonte (listada hoje)",
                }
