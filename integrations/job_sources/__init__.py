"""Fábrica de conectores a partir do watchlist.yaml."""
from __future__ import annotations

from typing import Any, Callable, Optional

import yaml

from integrations.job_sources.adzuna import AdzunaSource
from integrations.job_sources.ashby import AshbySource
from integrations.job_sources.base import HttpClient
from integrations.job_sources.github_issues import GitHubIssuesSource
from integrations.job_sources.greenhouse import GreenhouseSource
from integrations.job_sources.lever import LeverSource
from integrations.job_sources.remotive import RemotiveSource
from integrations.job_sources.smartrecruiters import SmartRecruitersSource


def load_watchlist(path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except FileNotFoundError:
        return {}


def build_sources(settings, watchlist: dict, http: Any = None,
                  title_filter: Optional[Callable[[str], bool]] = None) -> list[Any]:
    http = http or HttpClient(settings.user_agent, settings.http_delay_seconds)
    sources: list[Any] = []
    if watchlist.get("greenhouse"):
        sources.append(GreenhouseSource(watchlist["greenhouse"], http, title_filter))
    if watchlist.get("lever"):
        sources.append(LeverSource(watchlist["lever"], http, title_filter))
    if watchlist.get("ashby"):
        sources.append(AshbySource(watchlist["ashby"], http, title_filter))
    if watchlist.get("smartrecruiters"):
        sources.append(SmartRecruitersSource(watchlist["smartrecruiters"], http, title_filter))
    if watchlist.get("github"):
        sources.append(GitHubIssuesSource(watchlist["github"], http, getattr(settings, "github_token", None), title_filter))
    rem = watchlist.get("remotive") or {}
    if rem.get("enabled") and rem.get("queries"):
        sources.append(RemotiveSource(http, rem["queries"], limit=rem.get("limit", 50), title_filter=title_filter))
    az = watchlist.get("adzuna") or {}
    if az.get("enabled") and settings.adzuna_app_id and settings.adzuna_app_key:
        sources.append(AdzunaSource(
            settings.adzuna_app_id, settings.adzuna_app_key, http, az.get("queries", []),
            country=az.get("country", "br"), where=az.get("where", ""),
            max_days_old=az.get("max_days_old", 30), results_per_page=az.get("results_per_page", 20),
            max_calls=settings.adzuna_max_calls_per_run,
        ))
    return sources
