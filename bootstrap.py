"""Monta o contexto da aplicação (banco, perfil, Gmail, IA, fluxo de envio)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from config import Settings, load_settings
from database.db import Database
from modules.gmail_client import build_gmail
from modules.logging_utils import get_logger
from modules.outreach import Outreach
from modules.profile import Profile, load_profile


@dataclass
class AppContext:
    settings: Settings
    db: Database
    profile: Profile
    gmail: object
    outreach: Outreach
    ai: Optional[object] = None


def build_ai(settings: Settings):
    if not settings.anthropic_api_key:
        return None
    try:
        from integrations.ai.claude_client import ClaudeClient

        return ClaudeClient(settings.anthropic_api_key, settings.anthropic_model)
    except ImportError:
        get_logger().warning("pacote 'anthropic' não instalado; usando apenas modelos determinísticos")
        return None


def build_context(settings: Optional[Settings] = None, gmail=None, ai=None) -> AppContext:
    settings = settings or load_settings()
    db = Database(settings.db_path)
    profile = load_profile(settings.profile_path)
    gmail = gmail or build_gmail(settings)
    ai = ai if ai is not None else build_ai(settings)
    return AppContext(settings, db, profile, gmail, Outreach(db, settings, profile, gmail, ai), ai)
