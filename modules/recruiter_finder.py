"""Contatos de recrutamento com PROCEDÊNCIA obrigatória.

Regras (do briefing):
  - nunca inventar nomes ou e-mails; nunca deduzir nome.sobrenome@empresa.com;
  - e-mail só é aceito se estiver publicado numa fonte legítima (vaga, página
    institucional) ou for atestado pelo usuário COM URL de fonte;
  - sem e-mail verificável => contato "indisponível" + link/formulário oficial.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Optional

from database.db import Database, now_iso
from database.models import SENDABLE_EMAIL_STATUSES
from modules.company_research import PoliteFetcher, domain_of
from modules.job_search import normalize_company
from modules.utils import EMAIL_RE

SOURCE_TYPES = {
    "job_posting": "anúncio oficial da vaga",
    "company_careers_page": "página de carreiras da empresa",
    "company_contact_page": "página institucional de contato",
    "official_form": "formulário oficial (sem e-mail)",
    "manual_user_attested": "atestado pelo usuário (com URL da fonte)",
}
FREEMAIL = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "live.com", "icloud.com", "bol.com.br", "uol.com.br"}
_EMAIL_RE = EMAIL_RE
_BAD_LOCAL = re.compile(r"^(no-?reply|do-?not-?reply|mailer-daemon|postmaster|abuse)$", re.I)


@dataclass
class Validation:
    ok: bool
    email_status: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def extract_emails(text: str) -> list[str]:
    seen, out = set(), []
    for m in _EMAIL_RE.findall(text or ""):
        e = m.strip(".").lower()
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out


def validate_contact(email: Optional[str], source_type: str, source_url: str, source_text: Optional[str] = None,
                     attested: bool = False, company_domain: str = "") -> Validation:
    """Decide se um e-mail tem procedência aceitável. `source_text` = texto da fonte onde ele foi lido."""
    if not email:
        return Validation(True, "indisponivel", warnings=["sem e-mail: use o link/formulário oficial"])
    email = email.strip().lower()
    errors: list[str] = []
    warnings: list[str] = []
    if not _EMAIL_RE.fullmatch(email):
        errors.append("formato de e-mail inválido")
    if source_type not in SOURCE_TYPES or source_type == "official_form":
        errors.append(f"tipo de fonte inválido para e-mail: {source_type!r} (aceitos: {', '.join(k for k in SOURCE_TYPES if k != 'official_form')})")
    if not (source_url or "").lower().startswith(("https://", "http://")):
        errors.append("URL da fonte é obrigatória (e-mails deduzidos/sem fonte são rejeitados)")
    local, _, domain = email.partition("@")
    if _BAD_LOCAL.match(local):
        errors.append("endereço do tipo no-reply/automático")
    if source_type == "manual_user_attested":
        if not attested:
            errors.append("atestado do usuário ausente")
    elif source_text is None or email not in source_text.lower():
        errors.append("o e-mail não aparece literalmente no texto da fonte informada")
    if errors:
        return Validation(False, "nao_verificado", errors, warnings)
    if domain in FREEMAIL:
        warnings.append("domínio de e-mail gratuito: confirme que é um canal oficial de recrutamento")
    if company_domain and not domain.endswith(company_domain) and domain not in FREEMAIL:
        warnings.append(f"domínio ({domain}) difere do site da empresa ({company_domain}); pode ser consultoria de recrutamento")
    status = "atestado_usuario" if source_type == "manual_user_attested" else "verificado_publicado"
    return Validation(True, status, [], warnings)


def _snippet(text: str, email: str, width: int = 80) -> str:
    i = text.lower().find(email)
    return text[max(0, i - width): i + len(email) + width].replace("\n", " ").strip() if i >= 0 else ""


def add_contact(db: Database, company: str, *, name: str = "", role: str = "", email: Optional[str] = None,
                source_type: str = "", source_url: str = "", source_text: Optional[str] = None,
                attested: bool = False, profile_url: str = "", opportunity_id: Optional[int] = None,
                company_domain: str = "", is_demo: bool = False) -> tuple[Optional[int], Validation]:
    """Cria o contato. E-mail reprovado na validação NÃO é gravado (retorna id=None)."""
    v = validate_contact(email, source_type, source_url, source_text, attested, company_domain)
    if not v.ok:
        db.event("contact", None, "rejeitado", f"{email} :: {'; '.join(v.errors)}")
        return None, v
    email_n = email.strip().lower() if email else None
    if email_n:
        existing = db.one("SELECT id FROM contacts WHERE email = ?", [email_n])
        if existing:
            v.warnings.append("e-mail já cadastrado (não duplicado)")
            return existing["id"], v
    if email_n and db.one("SELECT 1 FROM suppression WHERE email = ?", [email_n]):
        v.ok = False
        v.errors.append("endereço está na lista de não contato")
        return None, v
    cid = db.insert("contacts", {
        "company_key": normalize_company(company), "company": company, "opportunity_id": opportunity_id,
        "name": name or None, "role": role or None, "email": email_n, "email_status": v.email_status,
        "source_type": source_type or None, "source_url": source_url or None,
        "evidence_snippet": _snippet(source_text, email_n) if (source_text and email_n) else None,
        "verified_at": now_iso() if email_n else None, "profile_url": profile_url or None,
        "warnings": json.dumps(v.warnings, ensure_ascii=False), "created_at": now_iso(), "is_demo": int(is_demo),
    })
    db.event("contact", cid, "criado", f"{v.email_status} via {source_type or 'sem e-mail'}")
    if opportunity_id:
        advance_crm(db, opportunity_id, "Contato identificado")
    return cid, v


def advance_crm(db: Database, opportunity_id: int, status: str) -> None:
    """Só avança o CRM se o status novo estiver à frente do atual (evita retrocessos)."""
    from database.models import CRM_STATUSES

    row = db.get("opportunities", opportunity_id)
    if not row:
        return
    cur = CRM_STATUSES.index(row["crm_status"]) if row["crm_status"] in CRM_STATUSES else 0
    if CRM_STATUSES.index(status) > cur:
        db.update("opportunities", opportunity_id, {"crm_status": status, "last_interaction_at": now_iso()})


def contacts_from_job_posting(db: Database, opportunity_id: int) -> list[int]:
    """Procura e-mails publicados no TEXTO da própria vaga (ex.: 'envie currículo para ...')."""
    opp = db.get("opportunities", opportunity_id)
    if not opp:
        return []
    text = opp.get("description") or ""
    ids = []
    for e in extract_emails(text):
        cid, _ = add_contact(
            db, opp["company"], name="", role="Contato publicado na vaga", email=e, source_type="job_posting",
            source_url=opp.get("url") or "", source_text=text, opportunity_id=opportunity_id,
        )
        if cid:
            ids.append(cid)
    return ids


class _Mailto(HTMLParser):
    def __init__(self):
        super().__init__()
        self.mails: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href.lower().startswith("mailto:"):
                self.mails.append(href[7:].split("?")[0])

    def handle_data(self, data):
        self.text.append(data)


def contacts_from_official_page(db: Database, fetcher: PoliteFetcher, company: str, url: str,
                                opportunity_id: Optional[int] = None, source_type: str = "company_careers_page",
                                company_domain: str = "") -> list[int]:
    """Lê UMA página institucional informada (robots.txt respeitado) e registra e-mails publicados nela."""
    html = fetcher.get(url)
    p = _Mailto()
    p.feed(html)
    visible = " ".join(p.text) + " " + " ".join(p.mails)
    ids = []
    for e in extract_emails(visible):
        cid, _ = add_contact(
            db, company, role="Contato institucional de recrutamento", email=e, source_type=source_type,
            source_url=url, source_text=visible, opportunity_id=opportunity_id,
            company_domain=company_domain or domain_of(url),
        )
        if cid:
            ids.append(cid)
    return ids


def add_contact_without_email(db: Database, company: str, profile_url: str, role: str = "",
                              name: str = "", opportunity_id: Optional[int] = None) -> int:
    """Registra apenas o link profissional/formulário oficial (sem e-mail)."""
    cid, _ = add_contact(db, company, name=name, role=role, email=None, profile_url=profile_url,
                         source_type="official_form", source_url=profile_url, opportunity_id=opportunity_id)
    return cid  # type: ignore[return-value]


# ------------------------------------------------------------------ LGPD
def sendable(contact: dict) -> tuple[bool, str]:
    if contact.get("do_not_contact"):
        return False, "contato marcado como 'não contatar'"
    if not contact.get("email"):
        return False, "contato sem e-mail verificável"
    if contact.get("email_status") not in SENDABLE_EMAIL_STATUSES:
        return False, "e-mail sem procedência verificada"
    return True, ""


def mark_do_not_contact(db: Database, contact_id: int, reason: str = "") -> None:
    c = db.get("contacts", contact_id)
    if not c:
        return
    db.update("contacts", contact_id, {"do_not_contact": 1, "dnc_reason": reason or "solicitado"})
    if c.get("email"):
        db.execute("INSERT OR REPLACE INTO suppression (email, reason, added_at) VALUES (?,?,?)",
                   [c["email"], reason or "solicitado", now_iso()])
    db.event("contact", contact_id, "nao_contatar", reason)


def forget_contact(db: Database, contact_id: int, keep_suppression: bool = True) -> None:
    """Exclui o contato e seus e-mails (direito de exclusão). Mantém só o endereço na lista de supressão."""
    c = db.get("contacts", contact_id)
    if not c:
        return
    if keep_suppression and c.get("do_not_contact") and c.get("email"):
        db.execute("INSERT OR REPLACE INTO suppression (email, reason, added_at) VALUES (?,?,?)",
                   [c["email"], c.get("dnc_reason") or "solicitado", now_iso()])
    db.delete("contacts", contact_id)
    db.event("contact", contact_id, "excluido", "dados removidos")


def set_crm(db: Database, opportunity_id: int, status: str, next_action: str = "") -> None:
    """Define o status do CRM de forma explícita (permite 'voltar', ex.: Resposta recebida)."""
    from database.models import CRM_STATUSES

    if status not in CRM_STATUSES:
        raise ValueError(f"status de CRM inválido: {status}")
    data = {"crm_status": status, "last_interaction_at": now_iso()}
    if next_action:
        data["next_action"] = next_action
    db.update("opportunities", opportunity_id, data)
