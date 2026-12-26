"""Cliente Gmail (rascunhos, envio de rascunho aprovado, leitura de respostas) + simulador local."""
from __future__ import annotations

import base64
import html
import mimetypes
import re
import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

# compose: criar rascunhos e enviar | readonly: detectar respostas nas threads que enviamos
SCOPES = [
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.readonly",
]

OPT_OUT_RE = re.compile(
    r"n[aã]o (?:me )?(?:envie|enviem|entre|entrem|contate|procure)|pare de (?:enviar|me)|"
    r"remov(?:a|er|am) (?:meu|o meu|me)|descadastr|unsubscribe|stop (?:emailing|contacting)|"
    r"do not contact|don't contact",
    re.I,
)
_AUTO_SUBJ_RE = re.compile(
    r"resposta autom[aá]tica|automatic reply|out of office|ausente|fora do escrit[oó]rio|auto[- ]?reply",
    re.I,
)
_POSITIVE_RE = re.compile(
    r"\b(entrevista|agendar|conversa|pr[oó]xima etapa|interview|schedule|next step)\b",
    re.I,
)
_NEGATIVE_RE = re.compile(
    r"\b(infelizmente|n[aã]o seguiremos|outro candidato|unfortunately|other candidates|not move forward)\b",
    re.I,
)
_LINK_RE = re.compile(r"(https?://\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)")


def _body_to_html(body: str) -> str:
    parts: list[str] = []
    pos = 0
    for m in _LINK_RE.finditer(body):
        parts.append(html.escape(body[pos : m.start()]))
        tok = m.group(1)
        trimmed = tok.rstrip(".,;:!?)\"'")
        trail = tok[len(trimmed):]
        escaped = html.escape(trimmed)
        href = f"mailto:{escaped}" if "@" in trimmed and not trimmed.lower().startswith("http") else escaped
        parts.append(f'<a href="{href}">{escaped}</a>{html.escape(trail)}')
        pos = m.end()
    parts.append(html.escape(body[pos:]))
    content = "".join(parts).replace("\n", "<br>\n")
    return f'<div style="font-family:sans-serif;font-size:14px;line-height:1.5;">{content}</div>'


def build_raw_message(to: str, subject: str, body: str, sender: Optional[str] = None,
                      attachment_path: Optional[str] = None) -> str:
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    if sender:
        msg["From"] = sender
    msg.set_content(body)
    msg.add_alternative(_body_to_html(body), subtype="html")
    if attachment_path:
        p = Path(attachment_path)
        if not p.exists():
            raise FileNotFoundError(f"anexo não encontrado: {p}")
        ctype, _ = mimetypes.guess_type(p.name)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def classify_reply(from_header: str) -> str:
    low = (from_header or "").lower()
    return "bounce" if ("mailer-daemon" in low or "postmaster" in low) else "reply"


def classify_message(
    from_header: str,
    subject: str = "",
    snippet: str = "",
    headers: Optional[dict[str, str]] = None,
) -> str:
    """Classifica uma mensagem recebida na thread."""
    if classify_reply(from_header) == "bounce":
        return "bounce"
    hdr = {str(k).lower(): str(v).strip().lower() for k, v in (headers or {}).items()}
    auto_sub = hdr.get("auto-submitted", "")
    if (auto_sub and auto_sub != "no") or hdr.get("x-autoreply") or _AUTO_SUBJ_RE.search(subject or ""):
        return "auto_reply"
    combined = f"{subject}\n{snippet}"
    if OPT_OUT_RE.search(combined):
        return "opt_out"
    if _POSITIVE_RE.search(combined):
        return "positive"
    if _NEGATIVE_RE.search(combined):
        return "negative"
    return "reply"


class GmailClient:
    """Fala com a API oficial. `service` vem de integrations.gmail.auth.get_service."""

    def __init__(self, service, user_id: str = "me", sender_email: Optional[str] = None):
        self.service, self.user_id, self.sender_email = service, user_id, sender_email

    def create_draft(self, to, subject, body, attachment_path=None) -> dict:
        raw = build_raw_message(to, subject, body, None, attachment_path)
        res = self.service.users().drafts().create(userId=self.user_id, body={"message": {"raw": raw}}).execute()
        msg = res.get("message", {})
        return {"draft_id": res["id"], "message_id": msg.get("id"), "thread_id": msg.get("threadId")}

    def update_draft(self, draft_id, to, subject, body, attachment_path=None) -> dict:
        raw = build_raw_message(to, subject, body, None, attachment_path)
        res = self.service.users().drafts().update(
            userId=self.user_id, id=draft_id, body={"message": {"raw": raw}}).execute()
        msg = res.get("message", {})
        return {"draft_id": res["id"], "message_id": msg.get("id"), "thread_id": msg.get("threadId")}

    def send_draft(self, draft_id) -> dict:
        res = self.service.users().drafts().send(userId=self.user_id, body={"id": draft_id}).execute()
        return {"message_id": res.get("id"), "thread_id": res.get("threadId")}

    def delete_draft(self, draft_id) -> None:
        self.service.users().drafts().delete(userId=self.user_id, id=draft_id).execute()

    def thread_replies(self, thread_id, my_email: str) -> list[dict]:
        t = self.service.users().threads().get(
            userId=self.user_id, id=thread_id, format="metadata",
            metadataHeaders=["From", "Date", "Subject", "Auto-Submitted", "X-Autoreply"]).execute()
        out = []
        for m in t.get("messages", []):
            headers = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
            frm = headers.get("from", "")
            if "SENT" in m.get("labelIds", []) or my_email.lower() in frm.lower():
                continue
            subj = headers.get("subject", "")
            snip = m.get("snippet", "")
            out.append({
                "id": m.get("id"), "from": frm, "date": headers.get("date", ""),
                "subject": subj, "snippet": snip, "headers": headers,
                "kind": classify_message(frm, subj, snip, headers),
            })
        return out


class SimulatedGmail:
    """Mesma interface, 100% local. Nada é enviado nem criado no Gmail."""

    sender_email = "simulado@local"

    def __init__(self):
        self.drafts: dict[str, dict] = {}
        self.sent: list[dict] = []
        self.replies: dict[str, list[dict]] = {}

    def create_draft(self, to, subject, body, attachment_path=None) -> dict:
        uid = uuid.uuid4().hex[:10]
        d = {"draft_id": f"SIM-DRAFT-{uid}", "message_id": f"SIM-MSG-{uid}", "thread_id": f"SIM-THREAD-{uid}"}
        self.drafts[d["draft_id"]] = {"to": to, "subject": subject, "body": body, "attachment": attachment_path, **d}
        return d

    def update_draft(self, draft_id, to, subject, body, attachment_path=None) -> dict:
        uid = draft_id.rsplit("-", 1)[-1]
        d = {"draft_id": draft_id, "message_id": f"SIM-MSG-{uid}", "thread_id": f"SIM-THREAD-{uid}"}
        self.drafts[draft_id] = {"to": to, "subject": subject, "body": body, "attachment": attachment_path, **d}
        return d

    def send_draft(self, draft_id) -> dict:
        d = self.drafts.pop(draft_id, None)
        if d is None:
            uid = draft_id.rsplit("-", 1)[-1]
            d = {"draft_id": draft_id, "message_id": f"SIM-MSG-{uid}", "thread_id": f"SIM-THREAD-{uid}"}
        self.sent.append(d)
        return {"message_id": d["message_id"], "thread_id": d["thread_id"]}

    def delete_draft(self, draft_id) -> None:
        self.drafts.pop(draft_id, None)

    def thread_replies(self, thread_id, my_email) -> list[dict]:
        return list(self.replies.get(thread_id, []))

    def simulate_reply(
        self,
        thread_id: str,
        snippet: str,
        from_addr: str = "recrutador@example.com",
        subject: str = "",
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        hdr = dict(headers or {})
        self.replies.setdefault(thread_id, []).append({
            "id": f"SIM-REPLY-{len(self.replies.get(thread_id, [])) + 1}",
            "from": from_addr, "date": "", "subject": subject,
            "snippet": snippet, "headers": hdr,
            "kind": classify_message(from_addr, subject, snippet, hdr),
        })


def build_gmail(settings):
    if settings.is_simulation:
        return SimulatedGmail()
    from integrations.gmail.auth import get_service

    service, email = get_service(settings.client_secret_file, settings.token_file, SCOPES)
    return GmailClient(service, sender_email=email)
