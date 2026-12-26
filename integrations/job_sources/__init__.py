"""Fábrica de conectores a partir do watchlist.yaml."""
from __future__ import annotations

from typing import Callable, Optional

import yaml

from integrations.job_sources.adzuna import AdzunaSource
from integrations.job_sources.base import HttpClient
from integrations.job_sources.greenhouse import GreenhouseSource
from integrations.job_sources.lever import LeverSource


def load_watchlist(path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except FileNotFoundError:
        return {}


def build_sources(settings, watchlist: dict, http: Optional[HttpClient] = None,
                  title_filter: Optional[Callable[[str], bool]] = None) -> list:
    http = http or HttpClient(settings.user_agent, settings.http_delay_seconds)
    sources = []
    if watchlist.get("greenhouse"):
        sources.append(GreenhouseSource(watchlist["greenhouse"], http, title_filter))
    if watchlist.get("lever"):
        sources.append(LeverSource(watchlist["lever"], http, title_filter))
    az = watchlist.get("adzuna") or {}
    if az.get("enabled") and settings.adzuna_app_id and settings.adzuna_app_key:
        sources.append(AdzunaSource(
            settings.adzuna_app_id, settings.adzuna_app_key, http, az.get("queries", []),
            country=az.get("country", "br"), where=az.get("where", ""),
            max_days_old=az.get("max_days_old", 30), results_per_page=az.get("results_per_page", 20),
            max_calls=settings.adzuna_max_calls_per_run,
        ))
    return sources
