"""Cliente Gmail (rascunhos, envio de rascunho aprovado, leitura de respostas) + simulador local."""
from __future__ import annotations

import base64
import mimetypes
import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

# compose: criar rascunhos e enviar | readonly: detectar respostas nas threads que enviamos
SCOPES = [
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.readonly",
]


def build_raw_message(to: str, subject: str, body: str, sender: Optional[str] = None,
                      attachment_path: Optional[str] = None) -> str:
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    if sender:
        msg["From"] = sender
    msg.set_content(body)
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
            metadataHeaders=["From", "Date", "Subject"]).execute()
        out = []
        for m in t.get("messages", []):
            headers = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
            frm = headers.get("from", "")
            if "SENT" in m.get("labelIds", []) or my_email.lower() in frm.lower():
                continue
            out.append({"id": m.get("id"), "from": frm, "date": headers.get("date", ""),
                        "snippet": m.get("snippet", ""), "kind": classify_reply(frm)})
        return out


class SimulatedGmail:
    """Mesma interface, 100% local. Nada é enviado nem criado no Gmail.

    Cada comando da CLI roda em um processo novo, então o simulador NÃO depende de estado em
    memória: IDs são únicos e operações sobre rascunhos desconhecidos são tolerantes.
    """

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
        if d is None:  # rascunho criado por outro processo: apenas registra o envio simulado
            uid = draft_id.rsplit("-", 1)[-1]
            d = {"draft_id": draft_id, "message_id": f"SIM-MSG-{uid}", "thread_id": f"SIM-THREAD-{uid}"}
        self.sent.append(d)
        return {"message_id": d["message_id"], "thread_id": d["thread_id"]}

    def delete_draft(self, draft_id) -> None:
        self.drafts.pop(draft_id, None)

    def thread_replies(self, thread_id, my_email) -> list[dict]:
        return list(self.replies.get(thread_id, []))

    def simulate_reply(self, thread_id: str, snippet: str, from_addr: str = "recrutador@example.com") -> None:
        self.replies.setdefault(thread_id, []).append(
            {"id": f"SIM-REPLY-{len(self.replies.get(thread_id, [])) + 1}", "from": from_addr, "date": "",
             "snippet": snippet, "kind": classify_reply(from_addr)})


def build_gmail(settings):
    if settings.is_simulation:
        return SimulatedGmail()
    from integrations.gmail.auth import get_service

    service, email = get_service(settings.client_secret_file, settings.token_file, SCOPES)
    return GmailClient(service, sender_email=email)
