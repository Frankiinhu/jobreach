"""Configuração central do projeto.

Valores sensíveis (chaves de API, caminhos de credenciais) vêm de variáveis de
ambiente / arquivo .env. Nada sensível fica no código-fonte.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

BASE_DIR = Path(__file__).resolve().parent

# Tetos definidos no briefing. O .env só pode REDUZIR esses valores, nunca aumentar.
HARD_MAX_PER_DAY = 5
HARD_MAX_PER_WEEK = 20

# simulation: nada sai do computador (rascunhos e envios são simulados)
# drafts:     cria rascunhos reais no Gmail, mas o envio fica bloqueado
# live:       cria rascunhos e envia, SOMENTE após aprovação explícita
GMAIL_MODES = ("simulation", "drafts", "live")


def _clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _path(value: Optional[str], default: Path) -> Path:
    if not value:
        return default
    p = Path(value).expanduser()
    return p if p.is_absolute() else BASE_DIR / p


@dataclass(frozen=True)
class Settings:
    db_path: str
    profile_path: Path
    watchlist_path: Path
    gmail_mode: str
    max_per_day: int
    max_per_week: int
    followup_business_days: int
    client_secret_file: Path
    token_file: Path
    resume_attachment: Optional[Path]
    anthropic_api_key: Optional[str]
    anthropic_model: str
    adzuna_app_id: Optional[str]
    adzuna_app_key: Optional[str]
    adzuna_max_calls_per_run: int
    http_delay_seconds: float
    user_agent: str

    @property
    def is_simulation(self) -> bool:
        return self.gmail_mode == "simulation"

    @property
    def can_send(self) -> bool:
        return self.gmail_mode in ("simulation", "live")


def load_settings(env: Optional[Mapping[str, str]] = None, use_dotenv: bool = True) -> Settings:
    if env is None:
        if use_dotenv:
            try:
                from dotenv import load_dotenv

                load_dotenv(BASE_DIR / ".env")
            except ImportError:  # python-dotenv é opcional
                pass
        env = os.environ

    mode = (env.get("GMAIL_MODE") or "simulation").strip().lower()
    if mode not in GMAIL_MODES:
        mode = "simulation"

    attach = env.get("RESUME_ATTACHMENT_PATH")
    return Settings(
        db_path=str(_path(env.get("DB_PATH"), BASE_DIR / "data" / "outreach.db")),
        profile_path=_path(env.get("PROFILE_PATH"), BASE_DIR / "profile.yaml"),
        watchlist_path=_path(env.get("WATCHLIST_PATH"), BASE_DIR / "watchlist.yaml"),
        gmail_mode=mode,
        max_per_day=_clamp_int(env.get("MAX_EMAILS_PER_DAY"), HARD_MAX_PER_DAY, 0, HARD_MAX_PER_DAY),
        max_per_week=_clamp_int(env.get("MAX_EMAILS_PER_WEEK"), HARD_MAX_PER_WEEK, 0, HARD_MAX_PER_WEEK),
        followup_business_days=_clamp_int(env.get("FOLLOWUP_BUSINESS_DAYS"), 7, 1, 30),
        client_secret_file=_path(env.get("GOOGLE_CLIENT_SECRET_FILE"), BASE_DIR / "secrets" / "client_secret.json"),
        token_file=_path(env.get("GOOGLE_TOKEN_FILE"), BASE_DIR / "secrets" / "token.json"),
        resume_attachment=_path(attach, BASE_DIR) if attach else None,
        anthropic_api_key=env.get("ANTHROPIC_API_KEY") or None,
        anthropic_model=env.get("ANTHROPIC_MODEL") or "claude-haiku-5-5",
        adzuna_app_id=env.get("ADZUNA_APP_ID") or None,
        adzuna_app_key=env.get("ADZUNA_APP_KEY") or None,
        adzuna_max_calls_per_run=_clamp_int(env.get("ADZUNA_MAX_CALLS_PER_RUN"), 12, 0, 100),
        http_delay_seconds=float(env.get("HTTP_DELAY_SECONDS") or 1.0),
        user_agent=env.get("HTTP_USER_AGENT") or "job-outreach-automation/1.0 (uso pessoal; respeita robots.txt)",
    )
