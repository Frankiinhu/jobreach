"""Utilidades compartilhadas pelas páginas do dashboard."""
from __future__ import annotations

import json

import streamlit as st

MODE_TEXT = {
    "simulation": ("info", "MODO SIMULAÇÃO: nada é criado no Gmail nem enviado. Ideal para testar."),
    "drafts": ("warning", "MODO RASCUNHOS: rascunhos reais são criados no Gmail; o envio está BLOQUEADO."),
    "live": ("error", "MODO LIVE: e-mails APROVADOS por você serão realmente enviados."),
}


def mode_banner(ctx) -> None:
    kind, text = MODE_TEXT[ctx.settings.gmail_mode]
    getattr(st, kind)(text)


def jload(value, default=None):
    try:
        return json.loads(value) if value else (default if default is not None else [])
    except (TypeError, ValueError):
        return default if default is not None else []


def include_demo() -> bool:
    return bool(st.session_state.get("include_demo", True))
