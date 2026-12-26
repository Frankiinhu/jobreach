"""GitHub Issues API (pública): repositórios de vagas como backend-br/vagas."""
from __future__ import annotations

import re
from typing import Callable, Iterator, Optional

BASE = "https://api.github.com/repos"
_BRACKET_RE = re.compile(r"^\s*\[([^\]]+)\]\s*")
_COMPANY_RE = re.compile(r"\s+(?:@|na|at)\s+(.+)$", re.I)


def _parse_issue_title(raw_title: str, repo: str) -> tuple[str, str, str]:
    title = (raw_title or "").strip()
    location = ""
    m = _BRACKET_RE.match(title)
    if m:
        location = m.group(1).strip()
        title = title[m.end():].strip()
    company = repo
    mc = _COMPANY_RE.search(title)
    if mc:
        company = mc.group(1).strip()
        title = title[: mc.start()].strip()
    return title or raw_title.strip(), company, location


class GitHubIssuesSource:
    name = "github_issues"

    def __init__(
        self,
        repos: list[dict],
        http,
        token: Optional[str] = None,
        title_filter: Optional[Callable[[str], bool]] = None,
    ):
        self.repos = repos  # [{"repo": "backend-br/vagas", "labels": "...", "search_terms": [...]}]
        self.http = http
        self.token = token
        self.title_filter = title_filter or (lambda t: True)

    def fetch(self) -> Iterator[dict]:
        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        for cfg in self.repos:
            repo = cfg["repo"]
            params = {"state": "open", "per_page": 50}
            if cfg.get("labels"):
                lbl = cfg["labels"]
                params["labels"] = ",".join(lbl) if isinstance(lbl, list) else str(lbl)
            issues = self.http.get_json(f"{BASE}/{repo}/issues", params=params, headers=headers)
            for item in issues or []:
                if "pull_request" in item:
                    continue
                title, company, location = _parse_issue_title(item.get("title", ""), repo)
                if not self.title_filter(title):
                    continue
                yield {
                    "title": title,
                    "company": company,
                    "location": location,
                    "url": item.get("html_url", ""),
                    "description": item.get("body") or "",
                    "posting_status": "issue aberta",
                }
