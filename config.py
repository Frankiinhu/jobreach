"""Configuração central do projeto.

Valores sensíveis (chaves de API, caminhos de credenciais) vêm de variáveis de
ambiente / arquivo .env. Nada sensível fica no código-fonte.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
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
    ai_provider: str = "none"
    ai_base_url: Optional[str] = None
    ai_api_key: Optional[str] = None
    ai_model: Optional[str] = None
    adzuna_app_id: Optional[str] = None
    adzuna_app_key: Optional[str] = None
    adzuna_max_calls_per_run: int = 12
    github_token: Optional[str] = None
    http_delay_seconds: float = 1.0
    user_agent: str = "job-outreach-automation/1.0 (uso pessoal; respeita robots.txt)"
    resume_attachments: dict[str, Path] = field(default_factory=dict)
    demo_mode: bool = False
    semantic_backend: str = "none"
    semantic_model: Optional[str] = None
    semantic_base_url: str = "http://localhost:11434"
    semantic_weight: float = 0.20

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

    demo_mode = str(env.get("DEMO_MODE") or "").strip().lower() in ("1", "true", "yes", "on")
    mode = (env.get("GMAIL_MODE") or "simulation").strip().lower()
    if mode not in GMAIL_MODES or demo_mode:
        mode = "simulation"

    attach = env.get("RESUME_ATTACHMENT_PATH")
    area_attachments: dict[str, Path] = {}
    for area_code in ("A", "B", "C", "D"):
        val = (env.get(f"RESUME_ATTACHMENT_PATH_{area_code}") or "").strip()
        if val:
            area_attachments[area_code] = _path(val, BASE_DIR)
    anthropic_key = env.get("ANTHROPIC_API_KEY") or None
    ai_provider_raw = (env.get("AI_PROVIDER") or "").strip().lower()
    if ai_provider_raw in ("anthropic", "openai_compat", "none"):
        ai_provider = ai_provider_raw
    else:
        ai_provider = "anthropic" if anthropic_key else "none"
    raw_db_path = (env.get("DB_PATH") or "").strip()
    db_path = ":memory:" if raw_db_path == ":memory:" else str(_path(raw_db_path or None, BASE_DIR / "data" / "outreach.db"))
    sem_backend_raw = (env.get("SEMANTIC_BACKEND") or "none").strip().lower()
    sem_backend = sem_backend_raw if sem_backend_raw in ("none", "auto", "fastembed", "sentence_transformers", "ollama", "tfidf") else "none"
    try:
        sem_weight = float(env.get("SEMANTIC_WEIGHT") or 0.20)
    except (TypeError, ValueError):
        sem_weight = 0.20
    sem_weight = max(0.0, min(0.40, sem_weight))
    return Settings(
        db_path=db_path,
        profile_path=_path(env.get("PROFILE_PATH"), BASE_DIR / "profile.yaml"),
        watchlist_path=_path(env.get("WATCHLIST_PATH"), BASE_DIR / "watchlist.yaml"),
        gmail_mode=mode,
        max_per_day=_clamp_int(env.get("MAX_EMAILS_PER_DAY"), HARD_MAX_PER_DAY, 0, HARD_MAX_PER_DAY),
        max_per_week=_clamp_int(env.get("MAX_EMAILS_PER_WEEK"), HARD_MAX_PER_WEEK, 0, HARD_MAX_PER_WEEK),
        followup_business_days=_clamp_int(env.get("FOLLOWUP_BUSINESS_DAYS"), 7, 1, 30),
        client_secret_file=_path(env.get("GOOGLE_CLIENT_SECRET_FILE"), BASE_DIR / "secrets" / "client_secret.json"),
        token_file=_path(env.get("GOOGLE_TOKEN_FILE"), BASE_DIR / "secrets" / "token.json"),
        resume_attachment=_path(attach, BASE_DIR) if attach else None,
        resume_attachments=area_attachments,
        anthropic_api_key=anthropic_key,
        anthropic_model=env.get("ANTHROPIC_MODEL") or "claude-haiku-5-5",
        ai_provider=ai_provider,
        ai_base_url=(env.get("AI_BASE_URL") or "").strip() or None,
        ai_api_key=(env.get("AI_API_KEY") or "").strip() or None,
        ai_model=(env.get("AI_MODEL") or "").strip() or None,
        adzuna_app_id=env.get("ADZUNA_APP_ID") or None,
        adzuna_app_key=env.get("ADZUNA_APP_KEY") or None,
        adzuna_max_calls_per_run=_clamp_int(env.get("ADZUNA_MAX_CALLS_PER_RUN"), 12, 0, 100),
        github_token=(env.get("GITHUB_TOKEN") or "").strip() or None,
        http_delay_seconds=float(env.get("HTTP_DELAY_SECONDS") or 1.0),
        user_agent=env.get("HTTP_USER_AGENT") or "job-outreach-automation/1.0 (uso pessoal; respeita robots.txt)",
        demo_mode=demo_mode,
        semantic_backend=sem_backend,
        semantic_model=(env.get("SEMANTIC_MODEL") or "").strip() or None,
        semantic_base_url=(env.get("SEMANTIC_BASE_URL") or "http://localhost:11434").strip(),
        semantic_weight=sem_weight,
    )
