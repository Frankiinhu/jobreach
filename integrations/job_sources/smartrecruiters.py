"""SmartRecruiters Posting API (pública): api.smartrecruiters.com/v1/companies/{token}/postings."""
from __future__ import annotations

from typing import Callable, Iterator, Optional

from integrations.job_sources.base import html_to_text

BASE = "https://api.smartrecruiters.com/v1/companies"


class SmartRecruitersSource:
    name = "smartrecruiters"

    def __init__(self, boards: list[dict], http, title_filter: Optional[Callable[[str], bool]] = None):
        self.boards = boards  # [{"name": "Empresa", "token": "slug-company"}]
        self.http = http
        self.title_filter = title_filter or (lambda t: True)

    def fetch(self) -> Iterator[dict]:
        for b in self.boards:
            token = b["token"]
            data = self.http.get_json(f"{BASE}/{token}/postings", params={"limit": 100})
            for p in (data or {}).get("content", []):
                title = p.get("name", "")
                if not self.title_filter(title):
                    continue
                pid = p["id"]
                detail = self.http.get_json(f"{BASE}/{token}/postings/{pid}") or {}
                loc = p.get("location") or {}
                loc_parts = [x for x in (loc.get("city"), loc.get("region")) if x]
                location = ", ".join(loc_parts)
                sections = ((detail.get("jobAd") or {}).get("sections") or {})
                desc_parts = []
                for key in ("jobDescription", "qualifications", "additionalInformation"):
                    sec = sections.get(key) or {}
                    txt = html_to_text(sec.get("text", ""))
                    if txt:
                        desc_parts.append(txt)
                url = detail.get("postingUrl") or f"https://jobs.smartrecruiters.com/{token}/{pid}"
                yield {
                    "title": title,
                    "company": b.get("name", token),
                    "location": location,
                    "url": url,
                    "description": "\n\n".join(desc_parts),
                    "modality": "remota" if loc.get("remote") else "",
                    "posting_status": "ativa na fonte (listada hoje)",
                }
