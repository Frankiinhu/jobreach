"""Fluxo de abordagem: preparar -> (editar) -> APROVAR -> enviar, com todas as travas.

Garantias implementadas aqui:
  - nada é enviado sem status 'aprovado' (editar após aprovar exige nova aprovação);
  - só contatos com e-mail de procedência verificada e sem 'não contatar';
  - 1 primeiro contato e 1 follow-up por contato (também garantido por índices únicos no banco);
  - tetos de 5/dia e 20/semana (janela móvel de 7 dias);
  - modo 'drafts' bloqueia envio; contatos de demonstração nunca são enviados em modo 'live';
  - guardrails reexecutados na aprovação e no envio.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from database.db import Database
from database.models import FIRST_CONTACT_KINDS, PENDING_EMAIL_STATUSES
from modules.email_checks import has_mx
from modules.email_generator import generate_email
from modules.followup_manager import followup_due_date
from modules.gmail_client import OPT_OUT_RE, classify_message
from modules.guardrails import GuardrailReport, validate_email
from modules.profile import Profile
from modules.recruiter_finder import advance_crm, mark_do_not_contact, sendable, set_crm
from modules.utils import demo_clause


class OutreachError(Exception): ...
class NotApproved(OutreachError): ...
class SendBlocked(OutreachError): ...
class LimitReached(OutreachError): ...
class ContactNotSendable(OutreachError): ...
class DuplicateContact(OutreachError): ...
class GuardrailFailed(OutreachError): ...


class Outreach:
    def __init__(self, db: Database, settings, profile: Profile, gmail, ai=None,
                 clock: Callable[[], datetime] = datetime.now, profile_is_example: bool = False):
        self.db, self.settings, self.profile, self.gmail, self.ai, self.clock = db, settings, profile, gmail, ai, clock
        self.profile_is_example = profile_is_example

    # ------------------------------------------------------------ utilidades
    def _ts(self) -> str:
        return self.clock().isoformat(timespec="seconds")

    def attachment_for(self, area: Optional[str] = None) -> Optional[str]:
        area_map = getattr(self.settings, "resume_attachments", None) or {}
        if area and area in area_map:
            ap = Path(area_map[area])
            if ap.exists():
                return str(ap)
        p = self.settings.resume_attachment
        return str(p) if p and Path(p).exists() else None

    def pending_emails(self, include_demo: bool = True) -> list[dict]:
        """Lista e-mails pendentes (aguardando aprovação ou aprovados) respeitando modo e demo."""
        statuses_sql = ",".join(f"'{s}'" for s in PENDING_EMAIL_STATUSES)
        d_clause = demo_clause(include_demo, "c.")
        return self.db.query(
            "SELECT e.*, c.name AS cname, c.email AS cemail, c.company AS ccompany "
            "FROM emails e JOIN contacts c ON c.id = e.contact_id "
            f"WHERE e.status IN ({statuses_sql}) AND e.simulated = ?{d_clause} ORDER BY e.id",
            [int(self.settings.is_simulation)],
        )

    def _email(self, email_id: int) -> dict:
        em = self.db.get("emails", email_id)
        if not em:
            raise OutreachError(f"e-mail {email_id} não encontrado")
        return em

    def _contact(self, contact_id: int) -> dict:
        contact = self.db.get("contacts", contact_id)
        if not contact:
            raise OutreachError(f"contato {contact_id} não encontrado")
        return contact

    def _check(self, em: dict, contact: dict) -> list[str]:
        opp = self.db.get("opportunities", em["opportunity_id"]) if em["opportunity_id"] else {}
        rep = validate_email(em["subject"], em["body"], self.profile, kind=em["kind"],
                             has_attachment=bool(em["attachment_path"]),
                             ignore_terms=[(opp or {}).get("title", ""), (opp or {}).get("company", ""), contact.get("company", "")])
        if not rep.ok:
            raise GuardrailFailed("; ".join(rep.errors))
        return rep.warnings

    def preview_check(self, email_id: int, subject: str, body: str) -> GuardrailReport:
        """Executa os guardrails em modo prévia (sem lançar exceção)."""
        em = self._email(email_id)
        contact = self.db.get("contacts", em["contact_id"]) or {}
        opp = self.db.get("opportunities", em["opportunity_id"]) if em["opportunity_id"] else {}
        return validate_email(
            subject,
            body,
            self.profile,
            kind=em["kind"],
            has_attachment=bool(em["attachment_path"]),
            ignore_terms=[(opp or {}).get("title", ""), (opp or {}).get("company", ""), contact.get("company", "")],
        )

    # ----------------------------------------------------------- quotas
    def sent_counts(self) -> tuple[int, int]:
        now = self.clock()
        day0 = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
        week0 = (now - timedelta(days=7)).isoformat(timespec="seconds")
        sim = int(self.settings.is_simulation)
        q = "SELECT COUNT(*) FROM emails WHERE status='enviado' AND simulated=? AND sent_at>=?"
        return int(self.db.scalar(q, [sim, day0])), int(self.db.scalar(q, [sim, week0]))

    def remaining_quota(self) -> dict:
        d, w = self.sent_counts()
        return {"hoje": max(0, self.settings.max_per_day - d), "semana": max(0, self.settings.max_per_week - w),
                "enviados_hoje": d, "enviados_7_dias": w}

    def _check_limits(self) -> None:
        d, w = self.sent_counts()
        if d >= self.settings.max_per_day:
            raise LimitReached(f"limite diário atingido ({d}/{self.settings.max_per_day})")
        if w >= self.settings.max_per_week:
            raise LimitReached(f"limite semanal atingido ({w}/{self.settings.max_per_week})")

    # ---------------------------------------------------------- preparar
    def prepare_email(self, contact_id: int, opportunity_id: Optional[int] = None, kind: str = "vaga",
                      language: Optional[str] = None, area: Optional[str] = None) -> int:
        if kind == "followup":
            raise OutreachError("use prepare_followup() para follow-ups")
        contact = self.db.get("contacts", contact_id)
        if not contact:
            raise OutreachError("contato não encontrado")
        ok, why = sendable(contact)
        if not ok:
            raise ContactNotSendable(why)
        if self.db.one("SELECT 1 FROM suppression WHERE email = ?", [contact["email"]]):
            raise ContactNotSendable("endereço na lista de não contato")
        if self.db.one(
            "SELECT id FROM emails WHERE contact_id=? AND kind IN ('vaga','espontanea','encaminhamento') AND status != 'descartado'",
            [contact_id],
        ):
            raise DuplicateContact("já existe um primeiro contato para este recrutador")
        opp = self.db.get("opportunities", opportunity_id) if opportunity_id else None
        resolved_area = area or (opp.get("area") if opp else None)
        attach = self.attachment_for(resolved_area)
        draft = generate_email(self.profile, contact, opp, kind, language, with_attachment=bool(attach),
                               ai=self.ai, area=area)
        if draft.errors:
            raise GuardrailFailed("; ".join(draft.errors))
        return self._store(contact, opp, draft, kind, attach)

    def prepare_followup(self, parent_email_id: int) -> int:
        parent = self._email(parent_email_id)
        if parent["status"] != "enviado" or parent["kind"] not in FIRST_CONTACT_KINDS:
            raise OutreachError("follow-up só é possível sobre um primeiro contato já enviado")
        if parent["reply_detected"]:
            raise OutreachError("já existe resposta: não enviar follow-up")
        contact = self._contact(parent["contact_id"])
        ok, why = sendable(contact)
        if not ok:
            raise ContactNotSendable(why)
        if self.db.one("SELECT id FROM emails WHERE contact_id=? AND kind='followup' AND status != 'descartado'",
                       [parent["contact_id"]]):
            raise DuplicateContact("máximo de um follow-up por contato")
        due = followup_due_date(parent["sent_at"], self.settings.followup_business_days)
        if self.clock().date() < due:
            raise OutreachError(f"follow-up só a partir de {due.isoformat()} ({self.settings.followup_business_days} dias úteis)")
        opp = self.db.get("opportunities", parent["opportunity_id"]) if parent["opportunity_id"] else None
        draft = generate_email(self.profile, contact, opp, "followup", parent["language"],
                               parent_subject=parent["subject"])
        if draft.errors:
            raise GuardrailFailed("; ".join(draft.errors))
        return self._store(contact, opp, draft, "followup", None, parent_id=parent_email_id)

    def _store(self, contact, opp, draft, kind, attach, parent_id=None) -> int:
        g = self.gmail.create_draft(contact["email"], draft.subject, draft.body, attach)
        try:
            eid = self.db.insert("emails", {
                "contact_id": contact["id"], "opportunity_id": opp["id"] if opp else None, "parent_email_id": parent_id,
                "kind": kind, "language": draft.language, "subject": draft.subject, "body": draft.body,
                "attachment_path": attach, "status": "aguardando_aprovacao",
                "gmail_draft_id": g["draft_id"], "gmail_message_id": g.get("message_id"), "gmail_thread_id": g.get("thread_id"),
                "created_at": self._ts(), "simulated": int(self.settings.is_simulation),
                "warnings": json.dumps(draft.warnings, ensure_ascii=False),
            })
        except sqlite3.IntegrityError as exc:
            self.gmail.delete_draft(g["draft_id"])
            raise DuplicateContact("envio duplicado bloqueado pelo banco") from exc
        if opp and kind != "followup":
            advance_crm(self.db, opp["id"], "E-mail preparado")
            advance_crm(self.db, opp["id"], "Aguardando aprovação")
            self.db.update("opportunities", opp["id"], {"next_action": "Revisar e aprovar o e-mail"})
        self.db.event("email", eid, "preparado", f"{kind} para contato {contact['id']} (IA: {draft.ai_used})")
        return eid

    # ---------------------------------------------------- editar / aprovar
    def update_email(self, email_id: int, subject: str, body: str) -> list[str]:
        em = self._email(email_id)
        if em["status"] not in PENDING_EMAIL_STATUSES:
            raise OutreachError(f"não é possível editar e-mail com status {em['status']}")
        contact = self._contact(em["contact_id"])
        candidate = {**em, "subject": subject, "body": body}
        warnings = self._check(candidate, contact)
        self.gmail.update_draft(em["gmail_draft_id"], contact["email"], subject, body, em["attachment_path"])
        self.db.update("emails", email_id, {"subject": subject, "body": body, "status": "aguardando_aprovacao",
                                            "approved_at": None, "warnings": json.dumps(warnings, ensure_ascii=False)})
        self.db.event("email", email_id, "editado", "volta para aprovação")
        return warnings

    def approve(self, email_id: int) -> None:
        em = self._email(email_id)
        if em["status"] != "aguardando_aprovacao":
            raise OutreachError(f"só e-mails 'aguardando_aprovacao' podem ser aprovados (atual: {em['status']})")
        contact = self._contact(em["contact_id"])
        ok, why = sendable(contact)
        if not ok:
            raise ContactNotSendable(why)
        if not self.settings.is_simulation and not contact.get("is_demo"):
            _, _, domain = (contact.get("email") or "").partition("@")
            if domain and has_mx(domain) is False:
                raise ContactNotSendable("domínio sem registro MX")
        self._check(em, contact)
        self.db.update("emails", email_id, {"status": "aprovado", "approved_at": self._ts()})
        self.db.event("email", email_id, "aprovado", "aprovação explícita do usuário")

    def discard(self, email_id: int) -> None:
        em = self._email(email_id)
        if em["status"] == "enviado":
            raise OutreachError("e-mail já enviado não pode ser descartado")
        if em["gmail_draft_id"]:
            try:
                self.gmail.delete_draft(em["gmail_draft_id"])
            except Exception:
                pass
        self.db.update("emails", email_id, {"status": "descartado"})
        self.db.event("email", email_id, "descartado", "")

    # ------------------------------------------------------------ enviar
    def send(self, email_id: int) -> dict:
        em = self._email(email_id)
        if em["status"] != "aprovado":
            raise NotApproved("envio exige aprovação explícita (status 'aprovado')")
        mode = self.settings.gmail_mode
        if mode == "drafts":
            raise SendBlocked("modo 'drafts': envio desabilitado (use GMAIL_MODE=live para enviar)")
        if mode == "live" and self.profile_is_example:
            raise SendBlocked("perfil de exemplo não pode enviar e-mails em modo live")
        contact = self._contact(em["contact_id"])
        if mode == "live" and contact.get("is_demo"):
            raise SendBlocked("contato de demonstração nunca é enviado em modo live")
        ok, why = sendable(contact)
        if not ok:
            raise ContactNotSendable(why)
        if self.db.one("SELECT 1 FROM suppression WHERE email = ?", [contact["email"]]):
            raise ContactNotSendable("endereço na lista de não contato")
        if em["kind"] == "followup":
            parent = self._email(em["parent_email_id"]) if em["parent_email_id"] else None
            if parent:
                self._sync_one(parent)
                parent = self._email(parent["id"])
                if parent["reply_detected"]:
                    self.db.update("emails", email_id, {"status": "descartado"})
                    raise SendBlocked("o recrutador já respondeu: follow-up descartado")
        self._check(em, contact)
        self._check_limits()
        try:
            res = self.gmail.send_draft(em["gmail_draft_id"])
        except Exception as exc:
            self.db.update("emails", email_id, {"status": "falhou"})
            self.db.event("email", email_id, "falha_envio", type(exc).__name__)
            raise OutreachError(f"falha ao enviar: {type(exc).__name__}") from exc
        self.db.update("emails", email_id, {
            "status": "enviado", "sent_at": self._ts(), "gmail_message_id": res.get("message_id"),
            "gmail_thread_id": res.get("thread_id") or em["gmail_thread_id"], "simulated": int(mode == "simulation"),
        })
        if em["opportunity_id"]:
            set_crm(self.db, em["opportunity_id"], "E-mail enviado",
                    "Aguardar resposta; follow-up sugerido após %d dias úteis" % self.settings.followup_business_days)
        self.db.event("email", email_id, "enviado", f"modo={mode}")
        return {"email_id": email_id, "mode": mode, **res}

    # -------------------------------------------------------- respostas
    def _my_email(self) -> str:
        return getattr(self.gmail, "sender_email", None) or self.profile.identity.get("email", "")

    def _sync_one(self, em: dict) -> bool:
        if not em.get("gmail_thread_id") or em["status"] != "enviado" or em["reply_detected"]:
            return bool(em.get("reply_detected"))
        found = False
        for r in self.gmail.thread_replies(em["gmail_thread_id"], self._my_email()):
            kind = r.get("kind")
            if not kind or kind == "reply":
                kind = classify_message(
                    r.get("from", ""), r.get("subject", ""), r.get("snippet", ""), r.get("headers")
                )
            if kind == "bounce":
                self.db.update("contacts", em["contact_id"], {"email_status": "nao_verificado"})
                self.db.event("email", em["id"], "devolvido", "e-mail devolvido (bounce); contato marcado como não verificado")
                if em["opportunity_id"]:
                    set_crm(self.db, em["opportunity_id"], "Em análise", "E-mail devolvido: verificar contato")
                continue
            if kind == "auto_reply":
                self.db.event("email", em["id"], "resposta_automatica", (r.get("subject") or r.get("snippet") or "")[:120])
                continue
            found = True
            snip = (r.get("snippet") or "")[:300]
            self.db.update("emails", em["id"], {"reply_detected": 1, "reply_snippet": snip, "reply_kind": kind})
            self.db.event("email", em["id"], "resposta", f"classificacao={kind}")
            next_action = "Ler e responder pessoalmente"
            if kind == "positive":
                next_action = "Responder e agendar conversa"
            elif kind == "negative":
                next_action = "Considerar encerrar"
            if em["opportunity_id"]:
                set_crm(self.db, em["opportunity_id"], "Resposta recebida", next_action)
            if kind == "opt_out" or OPT_OUT_RE.search(snip):
                mark_do_not_contact(self.db, em["contact_id"], "pedido de não contato detectado na resposta")
            statuses_sql = ",".join(f"'{s}'" for s in PENDING_EMAIL_STATUSES)
            self.db.execute(
                f"UPDATE emails SET status='descartado' WHERE contact_id=? AND kind='followup' AND status IN ({statuses_sql})",
                [em["contact_id"]],
            )
            break
        return found

    def sync_replies(self) -> int:
        sim = int(self.settings.is_simulation)
        rows = self.db.query(
            "SELECT * FROM emails WHERE status='enviado' AND reply_detected=0 AND gmail_thread_id IS NOT NULL AND simulated=?",
            [sim],
        )
        return sum(1 for em in rows if self._sync_one(em))
