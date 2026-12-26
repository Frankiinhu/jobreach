"""Monta o contexto da aplicação (banco, perfil, Gmail, IA, fluxo de envio)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from config import BASE_DIR, Settings, load_settings
from database.db import Database
from modules.gmail_client import build_gmail
from modules.logging_utils import get_logger
from modules.outreach import Outreach
from modules.profile import Profile, load_profile

EXAMPLE_PROFILE_PATH = BASE_DIR / "profile.example.yaml"
EXAMPLE_WATCHLIST_PATH = BASE_DIR / "watchlist.example.yaml"


@dataclass
class AppContext:
    settings: Settings
    db: Database
    profile: Profile
    gmail: object
    outreach: Outreach
    ai: Optional[object] = None
    profile_is_example: bool = False

    def reload_profile(self, profile: Optional[Profile] = None) -> Profile:
        if profile is not None:
            self.profile = profile
            self.profile_is_example = False
        elif self.settings.profile_path.exists():
            self.profile = load_profile(self.settings.profile_path)
            self.profile_is_example = False
        else:
            self.profile = load_profile(EXAMPLE_PROFILE_PATH)
            self.profile_is_example = True
        self.outreach.profile = self.profile
        self.outreach.profile_is_example = self.profile_is_example
        return self.profile


def build_ai(settings: Settings):
    provider = settings.ai_provider
    if provider == "none":
        return None
    if provider == "openai_compat":
        if not settings.ai_base_url or not settings.ai_model:
            get_logger().warning("AI_PROVIDER=openai_compat exige AI_BASE_URL e AI_MODEL")
            return None
        from integrations.ai.openai_compat import OpenAICompatClient

        return OpenAICompatClient(settings.ai_base_url, settings.ai_api_key, settings.ai_model)
    if provider == "anthropic":
        if not settings.anthropic_api_key:
            return None
        try:
            from integrations.ai.claude_client import ClaudeClient

            return ClaudeClient(settings.anthropic_api_key, settings.anthropic_model)
        except ImportError:
            get_logger().warning("pacote 'anthropic' não instalado; usando apenas modelos determinísticos")
            return None
    return None


def build_fetcher(settings: Settings):
    from integrations.job_sources.base import HttpClient
    from modules.company_research import PoliteFetcher

    http = HttpClient(settings.user_agent, settings.http_delay_seconds)
    return PoliteFetcher(settings.user_agent, http.get_text, delay=settings.http_delay_seconds)


def build_context(settings: Optional[Settings] = None, gmail=None, ai=None) -> AppContext:
    settings = settings or load_settings()
    db = Database(settings.db_path)
    if settings.profile_path.exists():
        profile = load_profile(settings.profile_path)
        is_example = False
    else:
        profile = load_profile(EXAMPLE_PROFILE_PATH)
        is_example = True
    gmail = gmail or build_gmail(settings)
    ai = ai if ai is not None else build_ai(settings)
    outreach = Outreach(db, settings, profile, gmail, ai, profile_is_example=is_example)
    return AppContext(settings, db, profile, gmail, outreach, ai, profile_is_example=is_example)


def build_demo_context() -> AppContext:
    """Cria contexto isolado em memória com dados fictícios (DEMO_MODE=1)."""
    from modules.demo import seed_demo

    settings = load_settings(
        env={
            "DB_PATH": ":memory:",
            "GMAIL_MODE": "simulation",
            "DEMO_MODE": "1",
            "PROFILE_PATH": str(EXAMPLE_PROFILE_PATH),
            "WATCHLIST_PATH": str(EXAMPLE_WATCHLIST_PATH),
        },
        use_dotenv=False,
    )
    ctx = build_context(settings=settings, ai=None)
    ctx.profile_is_example = True
    ctx.outreach.profile_is_example = True
    seed_demo(ctx)
    return ctx
