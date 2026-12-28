"""Lever Postings API (pública): api.lever.co/v0/postings/{empresa}."""
from __future__ import annotations

from typing import Iterator

from integrations.job_sources.base import BoardJobSource, html_to_text, normalize_workplace

BASE = "https://api.lever.co/v0/postings"


class LeverSource(BoardJobSource):
    name = "lever"

    def fetch(self) -> Iterator[dict]:
        for b in self.boards:
            token = b["token"]
            postings = self.http.get_json(f"{BASE}/{token}", params={"mode": "json"})
            for p in postings or []:
                title = p.get("text", "")
                if not self.title_filter(title):
                    continue
                cats = p.get("categories") or {}
                desc = p.get("descriptionPlain") or html_to_text(p.get("description", ""))
                for lst in p.get("lists") or []:  # listas costumam conter os requisitos
                    desc += f"\n{lst.get('text', '')}\n{html_to_text(lst.get('content', ''))}"
                yield {
                    "title": title, "company": b.get("name", token), "location": cats.get("location", ""),
                    "url": p.get("hostedUrl", ""), "description": desc,
                    "modality": normalize_workplace(p.get("workplaceType")),
                    "posting_status": "ativa na fonte (listada hoje)",
                }
