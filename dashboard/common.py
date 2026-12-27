"""Utilidades compartilhadas pelas páginas do dashboard (incluindo acessibilidade)."""
from __future__ import annotations

import json
from typing import Any

import streamlit as st

MODE_TEXT = {
    "simulation": ("info", "MODO SIMULAÇÃO: nada é criado no Gmail nem enviado. Ideal para testar."),
    "drafts": ("warning", "MODO RASCUNHOS: rascunhos reais são criados no Gmail; o envio está BLOQUEADO."),
    "live": ("error", "MODO LIVE: e-mails APROVADOS por você serão realmente enviados."),
}

_STATUS_LABELS = {
    "ok": "✅ [OK]",
    "warn": "⚠️ [AVISO]",
    "error": "❌ [ERRO]",
}


def status_text(level: str) -> str:
    """Retorna ícone + rótulo textual explícito (não depende apenas de cor)."""
    return _STATUS_LABELS.get(level, f"• [{level.upper()}]")


def apply_accessibility(high_contrast: bool = False, large_text: bool = False) -> None:
    """Injeta CSS acessível: foco visível para teclado e modos opcionais de alto contraste / texto ampliado."""
    rules: list[str] = [
        ":focus-visible { outline: 3px solid #1D4ED8 !important; outline-offset: 2px !important; }",
    ]
    if large_text:
        rules.extend([
            "html, body, .stApp { font-size: 18px !important; line-height: 1.6 !important; }",
            "p, li, label, caption, .stCaption, button, input, textarea { font-size: 1rem !important; }",
        ])
    if high_contrast:
        rules.extend([
            ".stApp, [data-testid='stSidebar'] { background-color: #FFFFFF !important; color: #000000 !important; }",
            "p, li, span, label, h1, h2, h3, h4, .stCaption { color: #000000 !important; }",
            "a { color: #0000EE !important; text-decoration: underline !important; }",
            "button, input, textarea, [data-testid='stVerticalBlockBorderWrapper'] { border: 2px solid #000000 !important; }",
            ":focus-visible { outline: 4px solid #000000 !important; outline-offset: 2px !important; }",
        ])
    st.markdown(f"<style>\n{chr(10).join(rules)}\n</style>", unsafe_allow_html=True)


def mode_banner(ctx: Any) -> None:
    kind, text = MODE_TEXT[ctx.settings.gmail_mode]
    getattr(st, kind)(text)


def jload(value: Any, default: Any = None) -> Any:
    try:
        return json.loads(value) if value else (default if default is not None else [])
    except (TypeError, ValueError):
        return default if default is not None else []


def include_demo() -> bool:
    return bool(st.session_state.get("include_demo", True))
