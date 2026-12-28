"""Indicadores calculados SOMENTE a partir de dados registrados."""
from __future__ import annotations

from typing import Optional

from database.db import Database
from database.models import PENDING_EMAIL_STATUSES, SENDABLE_EMAIL_STATUSES
from modules.utils import demo_clause


def _sql_in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{v}'" for v in values)


def overview(db: Database, settings, include_demo: bool = True) -> dict:
    sim = int(settings.is_simulation)
    d = lambda a="": demo_clause(include_demo, a)
    opp = lambda cond: int(db.scalar(f"SELECT COUNT(*) FROM opportunities WHERE {cond}{d()}"))
    sent = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.simulated=?{d('c.')}", [sim]))
    replies = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.reply_detected=1 AND e.simulated=?{d('c.')}", [sim]))
    pending_sql = _sql_in(PENDING_EMAIL_STATUSES)
    return {
        "vagas_encontradas": opp("1=1"),
        "vagas_compativeis": opp("score >= 70 AND passes_filters = 1"),
        "vagas_prioritarias": opp("score >= 85 AND passes_filters = 1"),
        "recrutadores_identificados": int(db.scalar(f"SELECT COUNT(*) FROM contacts WHERE email IS NOT NULL{d()}")),
        "emails_preparados": int(db.scalar(
            f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id "
            f"WHERE e.status IN ({pending_sql}) AND e.simulated=?{d('c.')}", [sim])),
        "emails_enviados": sent,
        "respostas_recebidas": replies,
        "processos_em_andamento": opp("crm_status = 'Processo seletivo iniciado'"),
        "taxa_resposta": response_rate(db, settings, include_demo),
    }


def response_rate(db: Database, settings, include_demo: bool = True) -> Optional[float]:
    sim = int(settings.is_simulation)
    sent = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.kind != 'followup' AND e.simulated=?{demo_clause(include_demo, 'c.')}", [sim]))
    if not sent:
        return None  # sem envios: não inventamos taxa
    replied = int(db.scalar(
        f"SELECT COUNT(*) FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.status='enviado' AND e.kind != 'followup' AND e.reply_detected=1 AND e.simulated=?{demo_clause(include_demo, 'c.')}", [sim]))
    return round(100 * replied / sent, 1)


def response_by_score_band(db: Database, settings, include_demo: bool = True) -> list[dict]:
    """Taxa de resposta de primeiros contatos agrupada por faixa de score da oportunidade."""
    sim = int(settings.is_simulation)
    rows = db.query(
        f"""SELECT o.score, e.reply_detected
            FROM emails e
            JOIN contacts c ON c.id = e.contact_id
            LEFT JOIN opportunities o ON o.id = e.opportunity_id
            WHERE e.status = 'enviado' AND e.kind != 'followup' AND e.simulated = ?
                  AND o.score IS NOT NULL{demo_clause(include_demo, 'c.')}""",
        [sim],
    )
    bands = [
        ("<55", lambda s: s < 55),
        ("55–69", lambda s: 55 <= s < 70),
        ("70–84", lambda s: 70 <= s < 85),
        ("85+", lambda s: s >= 85),
    ]
    out: list[dict] = []
    for label, pred in bands:
        matched = [r for r in rows if pred(float(r["score"]))]
        sent = len(matched)
        replied = sum(1 for r in matched if r["reply_detected"])
        rate = round(100.0 * replied / sent, 1) if sent else None
        out.append({"faixa": label, "enviados": sent, "respostas": replied, "taxa_resposta": rate})
    return out


def response_by(db: Database, settings, dimension: str, include_demo: bool = True) -> list[dict]:
    """Taxa de resposta de primeiros contatos por 'area', 'language' ou 'kind'."""
    expr_map = {
        "area": "COALESCE(o.area, '—')",
        "language": "COALESCE(e.language, '—')",
        "kind": "COALESCE(e.kind, '—')",
    }
    if dimension not in expr_map:
        raise ValueError(f"dimensão inválida: {dimension}")
    sim = int(settings.is_simulation)
    expr = expr_map[dimension]
    rows = db.query(
        f"""SELECT {expr} AS grupo,
                   COUNT(*) AS enviados,
                   SUM(CASE WHEN e.reply_detected = 1 THEN 1 ELSE 0 END) AS respostas
            FROM emails e
            JOIN contacts c ON c.id = e.contact_id
            LEFT JOIN opportunities o ON o.id = e.opportunity_id
            WHERE e.status = 'enviado' AND e.kind != 'followup' AND e.simulated = ?{demo_clause(include_demo, 'c.')}
            GROUP BY grupo
            ORDER BY enviados DESC, grupo ASC""",
        [sim],
    )
    out: list[dict] = []
    for r in rows:
        sent = int(r["enviados"] or 0)
        replied = int(r["respostas"] or 0)
        out.append({
            "grupo": r["grupo"],
            "enviados": sent,
            "respostas": replied,
            "taxa_resposta": round(100.0 * replied / sent, 1) if sent else None,
        })
    return out


def funnel(db: Database, settings, include_demo: bool = True) -> list[dict]:
    """Funil completo com conversão sobre etapa anterior e sobre o topo."""
    sim = int(settings.is_simulation)
    do = demo_clause(include_demo, "")
    do_o = demo_clause(include_demo, "o.")
    dc = demo_clause(include_demo, "c.")
    sendable_sql = _sql_in(SENDABLE_EMAIL_STATUSES)

    total_opps = int(db.scalar(f"SELECT COUNT(*) FROM opportunities WHERE 1=1{do}"))
    with_contact = int(db.scalar(
        f"""SELECT COUNT(DISTINCT o.id) FROM opportunities o
            JOIN contacts c ON (c.opportunity_id = o.id OR c.company_key = o.company_key)
            WHERE c.email IS NOT NULL AND c.email_status IN ({sendable_sql}){do_o}"""
    ))
    prepared_or_portal = int(db.scalar(
        f"""SELECT COUNT(DISTINCT o.id) FROM opportunities o
            WHERE (o.crm_status IN ('E-mail preparado','Aguardando aprovação','Candidatura via portal',
                                    'E-mail enviado','Follow-up pendente','Resposta recebida',
                                    'Processo seletivo iniciado','Sem retorno')
                   OR EXISTS (SELECT 1 FROM emails e JOIN contacts c ON c.id=e.contact_id
                              WHERE e.opportunity_id = o.id AND e.kind != 'followup'
                                AND e.status != 'descartado' AND e.simulated = ?{dc})){do_o}""",
        [sim],
    ))
    sent_or_portal = int(db.scalar(
        f"""SELECT COUNT(DISTINCT o.id) FROM opportunities o
            WHERE (o.crm_status IN ('Candidatura via portal','E-mail enviado','Follow-up pendente',
                                    'Resposta recebida','Processo seletivo iniciado','Sem retorno')
                   OR EXISTS (SELECT 1 FROM emails e JOIN contacts c ON c.id=e.contact_id
                              WHERE e.opportunity_id = o.id AND e.kind != 'followup'
                                AND e.status = 'enviado' AND e.simulated = ?{dc})){do_o}""",
        [sim],
    ))
    replied = int(db.scalar(
        f"""SELECT COUNT(DISTINCT o.id) FROM opportunities o
            WHERE (o.crm_status IN ('Resposta recebida','Processo seletivo iniciado')
                   OR EXISTS (SELECT 1 FROM emails e JOIN contacts c ON c.id=e.contact_id
                              WHERE e.opportunity_id = o.id AND e.kind != 'followup'
                                AND e.status = 'enviado' AND e.reply_detected = 1 AND e.simulated = ?{dc})){do_o}""",
        [sim],
    ))
    in_process = int(db.scalar(
        f"SELECT COUNT(*) FROM opportunities WHERE crm_status = 'Processo seletivo iniciado'{do}"
    ))

    stages = [
        ("Oportunidades identificadas", total_opps),
        ("Com contato verificável", with_contact),
        ("Preparadas ou portal", prepared_or_portal),
        ("Enviadas (e-mail ou portal)", sent_or_portal),
        ("Com resposta", replied),
        ("Processo seletivo", in_process),
    ]
    out: list[dict] = []
    prev: Optional[int] = None
    for name, count in stages:
        conv_prev = round(100.0 * count / prev, 1) if (prev and prev > 0) else None
        conv_top = round(100.0 * count / total_opps, 1) if total_opps > 0 else None
        out.append({
            "etapa": name,
            "quantidade": count,
            "conv_anterior_pct": conv_prev,
            "conv_topo_pct": conv_top,
        })
        prev = count
    return out


def top_companies(db: Database, n: int = 10, include_demo: bool = True) -> list[dict]:
    return db.query(
        f"""SELECT company, COUNT(*) AS vagas, ROUND(MAX(score),1) AS maior_score, ROUND(AVG(score),1) AS score_medio
            FROM opportunities WHERE passes_filters = 1{demo_clause(include_demo)}
            GROUP BY company_key ORDER BY maior_score DESC, vagas DESC LIMIT ?""", [n])


def jobs_by_area(db: Database, include_demo: bool = True) -> list[dict]:
    return db.query(
        f"SELECT area, COUNT(*) AS vagas, ROUND(AVG(score),1) AS score_medio FROM opportunities WHERE 1=1{demo_clause(include_demo)} GROUP BY area ORDER BY vagas DESC")


def jobs_by_status(db: Database, include_demo: bool = True) -> list[dict]:
    return db.query(
        f"SELECT crm_status, COUNT(*) AS vagas FROM opportunities WHERE 1=1{demo_clause(include_demo)} GROUP BY crm_status ORDER BY vagas DESC")
