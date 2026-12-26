"""Checagem opcional de registro MX do domínio (usa dnspython se instalado)."""
from __future__ import annotations

from functools import lru_cache
from typing import Optional


def _default_resolve_mx(domain: str):
    import dns.resolver  # type: ignore

    return dns.resolver.resolve(domain, "MX")


@lru_cache(maxsize=256)
def has_mx(domain: str) -> Optional[bool]:
    """Retorna True se o domínio tem MX, False se NXDOMAIN/NoAnswer, None se indisponível."""
    d = (domain or "").strip().lower().rstrip(".")
    if not d:
        return None
    try:
        answers = _default_resolve_mx(d)
        return bool(answers)
    except ImportError:
        return None
    except Exception as exc:
        if type(exc).__name__ in ("NXDOMAIN", "NoAnswer"):
            return False
        return None
