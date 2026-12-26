"""Adzuna API (agregador). Exige app_id/app_key gratuitos; há limite de chamadas.

Cada busca consome 1 chamada. `max_calls` protege a cota. Observação: a descrição
retornada costuma ser um trecho, então a pontuação pode ser menos precisa.
"""
from __future__ import annotations

from typing import Iterator

BASE = "https://api.adzuna.com/v1/api/jobs"


class AdzunaSource:
    name = "adzuna"

    def __init__(self, app_id: str, app_key: str, http, queries: list[str], country: str = "br",
                 where: str = "", max_days_old: int = 30, results_per_page: int = 20, max_calls: int = 12):
        self.app_id, self.app_key, self.http = app_id, app_key, http
        self.queries, self.country, self.where = queries, country, where
        self.max_days_old, self.results_per_page, self.max_calls = max_days_old, results_per_page, max_calls

    def fetch(self) -> Iterator[dict]:
        for q in self.queries[: self.max_calls]:
            params = {
                "app_id": self.app_id, "app_key": self.app_key, "what": q,
                "results_per_page": self.results_per_page, "max_days_old": self.max_days_old,
                "sort_by": "date", "content-type": "application/json",
            }
            if self.where:
                params["where"] = self.where
            data = self.http.get_json(f"{BASE}/{self.country}/search/1", params=params)
            for r in data.get("results", []):
                lo, hi = r.get("salary_min"), r.get("salary_max")
                yield {
                    "title": r.get("title", ""), "company": (r.get("company") or {}).get("display_name", ""),
                    "location": (r.get("location") or {}).get("display_name", ""),
                    "url": r.get("redirect_url", ""), "description": r.get("description", ""),
                    "salary_text": f"{lo:.0f}-{hi:.0f}" if lo and hi else "",
                    "posting_status": "listada na fonte (verifique se segue aberta)",
                }
