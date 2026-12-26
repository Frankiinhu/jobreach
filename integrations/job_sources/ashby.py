"""Ashby Posting API (pública): api.ashbyhq.com/posting-api/job-board/{token}."""
from __future__ import annotations

from typing import Callable, Iterator, Optional

from integrations.job_sources.base import html_to_text

BASE = "https://api.ashbyhq.com/posting-api/job-board"
_WORKPLACE = {"remote": "remota", "hybrid": "híbrida", "onsite": "presencial", "on-site": "presencial"}


class AshbySource:
    name = "ashby"

    def __init__(self, boards: list[dict], http, title_filter: Optional[Callable[[str], bool]] = None):
        self.boards = boards  # [{"name": "Empresa", "token": "slug-ashby"}]
        self.http = http
        self.title_filter = title_filter or (lambda t: True)

    def fetch(self) -> Iterator[dict]:
        for b in self.boards:
            token = b["token"]
            data = self.http.get_json(f"{BASE}/{token}")
            for j in (data or {}).get("jobs", []):
                title = j.get("title", "")
                if not self.title_filter(title):
                    continue
                wp = str(j.get("workplaceType") or "").lower().replace(" ", "")
                modality = _WORKPLACE.get(wp, "")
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
