"""Follow-ups: no máximo 1 por contato, ~7 dias úteis após o envio, nunca se houve resposta."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Iterable

from database.db import Database
from database.models import FIRST_CONTACT_KINDS
from modules.holidays_br import br_holidays
from modules.recruiter_finder import set_crm
from modules.utils import demo_clause


def add_business_days(start: date, n: int, holidays: Iterable[date] = ()) -> date:
    hol = set(holidays)
    d, added = start, 0
    while added < n:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in hol:
            added += 1
    return d


def followup_due_date(sent_at_iso: str, business_days: int, holidays: Iterable[date] = ()) -> date:
    sent_date = datetime.fromisoformat(sent_at_iso).date()
    hol = set(holidays) if holidays else (br_holidays(sent_date.year) | br_holidays(sent_date.year + 1))
    return add_business_days(sent_date, business_days, hol)


def due_followups(db: Database, settings, today: date, include_demo: bool = True) -> list[dict]:
    """E-mails de primeiro contato elegíveis a UM follow-up (sujeito à sua aprovação)."""
    d_clause = demo_clause(include_demo, "c.")
    kinds_sql = ",".join(f"'{k}'" for k in FIRST_CONTACT_KINDS)
    rows = db.query(
        f"""SELECT e.*, c.name AS contact_name, c.company AS contact_company
           FROM emails e JOIN contacts c ON c.id = e.contact_id
           WHERE e.status = 'enviado' AND e.kind IN ({kinds_sql})
             AND e.reply_detected = 0 AND c.do_not_contact = 0 AND e.simulated = ?{d_clause}
             AND NOT EXISTS (SELECT 1 FROM emails f WHERE f.contact_id = e.contact_id
                             AND f.kind = 'followup' AND f.status != 'descartado')""",
        [int(settings.is_simulation)],
    )
    out = []
    for r in rows:
        due = followup_due_date(r["sent_at"], settings.followup_business_days)
        if due <= today:
            opp = db.get("opportunities", r["opportunity_id"]) if r["opportunity_id"] else None
            if opp and opp["crm_status"] in ("Encerrado", "Processo seletivo iniciado", "Resposta recebida"):
                continue
            r["due_date"] = due.isoformat()
            out.append(r)
    return out


def refresh_crm(db: Database, settings, today: date) -> dict:
    """Atualiza status: 'Follow-up pendente' e 'Sem retorno'. Não envia nada."""
    pending = 0
    for r in due_followups(db, settings, today):
        if r["opportunity_id"]:
            opp = db.get("opportunities", r["opportunity_id"])
            if opp and opp["crm_status"] == "E-mail enviado":
                set_crm(db, r["opportunity_id"], "Follow-up pendente", "Preparar follow-up (aguarda sua aprovação)")
                pending += 1
    no_reply = 0
    sim = int(settings.is_simulation)
    for f in db.query(
        """SELECT e.* FROM emails e JOIN contacts c ON c.id = e.contact_id
           WHERE e.kind = 'followup' AND e.status = 'enviado' AND e.reply_detected = 0 AND e.simulated = ?
             AND (SELECT COALESCE(SUM(reply_detected),0) FROM emails x WHERE x.contact_id = e.contact_id) = 0""",
        [sim],
    ):
        if followup_due_date(f["sent_at"], settings.followup_business_days) <= today and f["opportunity_id"]:
            opp = db.get("opportunities", f["opportunity_id"])
            if opp and opp["crm_status"] in ("E-mail enviado", "Follow-up pendente"):
                set_crm(db, f["opportunity_id"], "Sem retorno", "Sem resposta após o follow-up; considerar encerrar")
                no_reply += 1
    return {"follow_up_pendente": pending, "sem_retorno": no_reply}
