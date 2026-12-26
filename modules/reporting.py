"""Indicadores calculados SOMENTE a partir de dados registrados."""
from __future__ import annotations

from typing import Optional

from database.db import Database


def _demo_clause(include_demo: bool, alias: str = "") -> str:
    return "" if include_demo else f" AND {alias}is_demo = 0"


def overview(db: Database, settings, include_demo: bool = True) -> dict:
    sim = int(settings.is_simulation)
    d = lambda a="": _demo_clause(include_demo, a)  # noqa: E731
    opp = lambda cond: int(db.scalar(f"SELECT COUNT(*) FROM opportunities WHERE {cond}{d()}"))  # noqa: E731
    sent = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.simulated=?{d('c.')}", [sim]))
    replies = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.reply_detected=1 AND e.simulated=?{d('c.')}", [sim]))
    return {
        "vagas_encontradas": opp("1=1"),
        "vagas_compativeis": opp("score >= 70 AND passes_filters = 1"),
        "vagas_prioritarias": opp("score >= 85 AND passes_filters = 1"),
        "recrutadores_identificados": int(db.scalar(f"SELECT COUNT(*) FROM contacts WHERE email IS NOT NULL{d()}")),
        "emails_preparados": int(db.scalar(
            f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status IN ('aguardando_aprovacao','aprovado'){d('c.')}")),
        "emails_enviados": sent,
        "respostas_recebidas": replies,
        "processos_em_andamento": opp("crm_status = 'Processo seletivo iniciado'"),
        "taxa_resposta": response_rate(db, settings, include_demo),
    }


def response_rate(db: Database, settings, include_demo: bool = True) -> Optional[float]:
    sim = int(settings.is_simulation)
    sent = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.kind != 'followup' AND e.simulated=?{_demo_clause(include_demo, 'c.')}", [sim]))
    if not sent:
        return None  # sem envios: não inventamos taxa
    replied = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.kind != 'followup' AND e.reply_detected=1 AND e.simulated=?{_demo_clause(include_demo, 'c.')}", [sim]))
    return round(100 * replied / sent, 1)


def top_companies(db: Database, n: int = 10, include_demo: bool = True) -> list[dict]:
    return db.query(
        f"""SELECT company, COUNT(*) AS vagas, ROUND(MAX(score),1) AS maior_score, ROUND(AVG(score),1) AS score_medio
            FROM opportunities WHERE passes_filters = 1{_demo_clause(include_demo)}
            GROUP BY company_key ORDER BY maior_score DESC, vagas DESC LIMIT ?""", [n])


def jobs_by_area(db: Database, include_demo: bool = True) -> list[dict]:
    return db.query(
        f"SELECT area, COUNT(*) AS vagas, ROUND(AVG(score),1) AS score_medio FROM opportunities WHERE 1=1{_demo_clause(include_demo)} GROUP BY area ORDER BY vagas DESC")


def jobs_by_status(db: Database, include_demo: bool = True) -> list[dict]:
    return db.query(
        f"SELECT crm_status, COUNT(*) AS vagas FROM opportunities WHERE 1=1{_demo_clause(include_demo)} GROUP BY crm_status ORDER BY vagas DESC")
