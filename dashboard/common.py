"""Utilidades compartilhadas pelas páginas do dashboard (incluindo acessibilidade)."""
from __future__ import annotations

from typing import Any, Optional, Sequence

import streamlit as st

from modules.utils import parse_json_field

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

jload = parse_json_field


def status_text(level: str) -> str:
    """Retorna ícone + rótulo textual explícito (não depende apenas de cor)."""
    return _STATUS_LABELS.get(level, f"• [{level.upper()}]")


def selected_row_index(event: Any, max_len: int) -> Optional[int]:
    """Extrai defensivamente o 1º índice selecionado em st.dataframe(on_select='rerun')."""
    rows = list(getattr(getattr(event, "selection", None), "rows", None) or [])
    if rows and 0 <= rows[0] < max_len:
        return int(rows[0])
    return None


def safe_index(options: Sequence[Any], value: Any) -> int:
    """Retorna o índice de `value` em `options`, ou 0 se ausente."""
    try:
        return list(options).index(value)
    except ValueError:
        return 0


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


def include_demo() -> bool:
    return bool(st.session_state.get("include_demo", True))
