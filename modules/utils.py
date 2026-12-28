"""Utilitários compartilhados (stdlib pura): regex, parsing JSON seguro, clamp numérico e filtro demo."""
from __future__ import annotations

import json
import re
from typing import Any

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")


def parse_json_field(value: Any, default: Any = None) -> Any:
    """Converte campo JSON vindo do SQLite ou já desserializado em list/dict sem lançar exceção."""
    fallback = [] if default is None else default
    if isinstance(value, (list, dict)):
        return value
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def clamp_int(value: Any, default: int, lo: int, hi: int) -> int:
    """Converte para int aplicando limites [lo, hi] com fallback seguro."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def clamp_float(value: Any, default: float, lo: float, hi: float) -> float:
    """Converte para float aplicando limites [lo, hi] com fallback seguro."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def demo_clause(include_demo: bool, alias: str = "", *, where: bool = False) -> str:
    """Gera cláusula SQL para ocultar registros de demonstração quando include_demo=False."""
    if include_demo:
        return ""
    keyword = "WHERE" if where else "AND"
    return f" {keyword} {alias}is_demo = 0"
