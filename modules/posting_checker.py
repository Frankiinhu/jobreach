"""Verificação periódica se vagas salvas ainda estão abertas (respeitando robots.txt)."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional

from database.db import Database
from modules.company_research import PoliteFetcher, RobotsDisallowed

_CLOSED_RE = re.compile(
    r"vaga encerrada|nao esta mais disponivel|não está mais disponível|"
    r"no longer accepting|position has been filled|job is no longer available|"
    r"esta vaga foi encerrada",
    re.I,
)


def _is_stale(checked_at: Optional[str], today: date, max_age_days: int) -> bool:
    if not checked_at:
        return True
    try:
        dt = datetime.fromisoformat(checked_at).date()
    except ValueError:
        return True
    return (today - dt).days >= max_age_days


def check_postings(
    db: Database,
    fetcher: PoliteFetcher,
    max_age_days: int = 3,
    limit: int = 30,
    today: Optional[date] = None,
    include_demo: bool = False,
) -> dict:
    """Verifica URLs de vagas abertas e atualiza posting_status e posting_checked_at."""
    ref = today or date.today()
    demo_clause = "" if include_demo else " AND is_demo = 0"
    rows = db.query(
        f"""SELECT id, url, posting_checked_at FROM opportunities
           WHERE url IS NOT NULL AND url != ''
             AND crm_status NOT IN ('Encerrado', 'Sem retorno'){demo_clause}
           ORDER BY posting_checked_at IS NOT NULL, posting_checked_at ASC"""
    )
    stats = {"verificadas": 0, "ativas": 0, "encerradas": 0, "bloqueadas_robots": 0, "erros": 0}
    for r in rows:
        if stats["verificadas"] >= limit:
            break
        if not _is_stale(r.get("posting_checked_at"), ref, max_age_days):
            continue
        url = r["url"]
        now_str = ref.isoformat()
        try:
            text = fetcher.get_optional(url) if hasattr(fetcher, "get_optional") else fetcher.get(url)
            if text is None:
                status = "encerrada (404/410)"
                stats["encerradas"] += 1
            elif _CLOSED_RE.search(text):
                status = "provavelmente encerrada"
                stats["encerradas"] += 1
            else:
                status = f"ativa (verificada em {now_str})"
                stats["ativas"] += 1
        except RobotsDisallowed:
            status = "não verificável (robots.txt)"
            stats["bloqueadas_robots"] += 1
        except Exception as exc:
            msg = str(exc)
            if "410" in msg or "404" in msg:
                status = "encerrada (404/410)"
                stats["encerradas"] += 1
            else:
                stats["erros"] += 1
                continue
        db.update("opportunities", r["id"], {"posting_status": status, "posting_checked_at": now_str})
        stats["verificadas"] += 1
    return stats
