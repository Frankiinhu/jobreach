import base64
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from email import message_from_bytes
from unittest import mock

from modules import followup_manager, reporting
from modules.followup_manager import add_business_days
from modules.gmail_client import GmailClient, build_raw_message
from modules.logging_utils import redact
from modules.outreach import (
    ContactNotSendable,
    DuplicateContact,
    GuardrailFailed,
    LimitReached,
    NotApproved,
    OutreachError,
    SendBlocked,
)
from modules.recruiter_finder import add_contact, mark_do_not_contact
from tests.helpers import TEST_PROFILE, make_env, seed_contact, seed_opp


def prepared(out, db, profile, n=1, **kw):
    cid = seed_contact(db, n)
    oid = seed_opp(db, profile, url=f"https://example.com/v/{n}", company=f"Empresa {n}")
    return cid, oid, out.prepare_email(cid, oid, "vaga", **kw)


def approved_and_sent(out, db, profile, n=1):
    cid, oid, eid = prepared(out, db, profile, n)
    out.approve(eid)
    out.send(eid)
    return cid, oid, eid


class ApprovalFlow(unittest.TestCase):
    def setUp(self):
        self.settings, self.db, self.profile, self.gmail, self.out, self.clock = make_env()

    def test_prepare_creates_draft_and_waits_for_approval(self):
        cid, oid, eid = prepared(self.out, self.db, self.profile)
        em = self.db.get("emails", eid)
        self.assertEqual(em["status"], "aguardando_aprovacao")
        self.assertIn(em["gmail_draft_id"], self.gmail.drafts)
        self.assertEqual(self.db.get("opportunities", oid)["crm_status"], "Aguardando aprovação")
        self.assertEqual(self.gmail.sent, [])

    def test_cannot_send_without_approval(self):
        _, _, eid = prepared(self.out, self.db, self.profile)
        with self.assertRaises(NotApproved):
            self.out.send(eid)
        self.assertEqual(self.gmail.sent, [])
        self.assertEqual(self.db.get("emails", eid)["status"], "aguardando_aprovacao")

    def test_approve_then_send_records_everything(self):
        cid, oid, eid = prepared(self.out, self.db, self.profile)
        self.out.approve(eid)
        res = self.out.send(eid)
        em = self.db.get("emails", eid)
        self.assertEqual((em["status"], em["simulated"]), ("enviado", 1))
        self.assertEqual(em["sent_at"], "2026-11-23T10:00:00")
        self.assertEqual(len(self.gmail.sent), 1)
        self.assertEqual(self.db.get("opportunities", oid)["crm_status"], "E-mail enviado")
        with self.assertRaises(NotApproved):  # reenvio do mesmo e-mail bloqueado
            self.out.send(eid)
        self.assertEqual(res["mode"], "simulation")

    def test_edit_after_approval_requires_new_approval(self):
        _, _, eid = prepared(self.out, self.db, self.profile)
        self.out.approve(eid)
        em = self.db.get("emails", eid)
        self.out.update_email(eid, em["subject"], em["body"] + "\nObrigado.")
        self.assertEqual(self.db.get("emails", eid)["status"], "aguardando_aprovacao")
        with self.assertRaises(NotApproved):
            self.out.send(eid)

    def test_guardrails_block_bad_edit_and_approval(self):
        _, _, eid = prepared(self.out, self.db, self.profile)
        em = self.db.get("emails", eid)
        with self.assertRaises(GuardrailFailed):
            self.out.update_email(eid, em["subject"], em["body"].replace("Python", "Python e Kubernetes", 1))
        # alteração direta no banco (bypass) é pega na aprovação
        self.db.update("emails", eid, {"body": em["body"] + "\nTenho 4 anos de experiência."})
        with self.assertRaises(GuardrailFailed):
            self.out.approve(eid)

    def test_duplicate_first_contact_blocked_but_allowed_after_discard(self):
        cid, oid, eid = prepared(self.out, self.db, self.profile)
        with self.assertRaises(DuplicateContact):
            self.out.prepare_email(cid, oid, "vaga")
        self.out.discard(eid)
        self.assertIsNotNone(self.out.prepare_email(cid, oid, "vaga"))

    def test_database_enforces_single_first_contact(self):
        import sqlite3
        cid, oid, eid = prepared(self.out, self.db, self.profile)
        row = {k: v for k, v in self.db.get("emails", eid).items() if k != "id"}
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.insert("emails", row)

    def test_contact_without_verified_email_or_dnc_blocked(self):
        cid, _ = add_contact(self.db, "X", name="Sem email", email=None, source_type="official_form", source_url="https://x.com/form")
        with self.assertRaises(ContactNotSendable):
            self.out.prepare_email(cid, None, "espontanea")
        c2 = seed_contact(self.db, 2)
        mark_do_not_contact(self.db, c2, "pediu")
        with self.assertRaises(ContactNotSendable):
            self.out.prepare_email(c2, None, "espontanea")

    def test_dnc_after_approval_blocks_send(self):
        cid, _, eid = prepared(self.out, self.db, self.profile)
        self.out.approve(eid)
        mark_do_not_contact(self.db, cid, "pediu agora")
        with self.assertRaises(ContactNotSendable):
            self.out.send(eid)
        self.assertEqual(self.gmail.sent, [])

    def test_attachment_only_when_file_exists(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(b"%PDF-1.4 teste")
        try:
            s, db, p, g, out, _ = make_env(RESUME_ATTACHMENT_PATH=f.name)
            cid, oid = seed_contact(db), seed_opp(db, p)
            eid = out.prepare_email(cid, oid)
            self.assertIn("anexo", db.get("emails", eid)["body"].lower())
            self.assertEqual(db.get("emails", eid)["attachment_path"], f.name)
            s2, db2, p2, g2, out2, _ = make_env(RESUME_ATTACHMENT_PATH="/nao/existe.pdf")
            eid2 = out2.prepare_email(seed_contact(db2), seed_opp(db2, p2))
            self.assertNotIn("anexo", db2.get("emails", eid2)["body"].lower())
        finally:
            os.unlink(f.name)


class Modes(unittest.TestCase):
    def test_drafts_mode_never_sends(self):
        s, db, p, g, out, _ = make_env(mode="drafts")
        cid, oid, eid = prepared(out, db, p)
        out.approve(eid)
        with self.assertRaises(SendBlocked):
            out.send(eid)
        self.assertEqual(g.sent, [])

    def test_live_mode_sends_real_contact_but_not_demo(self):
        s, db, p, g, out, _ = make_env(mode="live")
        cid, oid, eid = prepared(out, db, p)
        out.approve(eid)
        out.send(eid)
        self.assertEqual(db.get("emails", eid)["simulated"], 0)
        demo, _ = add_contact(db, "Demo", email="d@example.com", source_type="manual_user_attested",
                              source_url="https://example.com", attested=True, is_demo=True)
        e2 = out.prepare_email(demo, None, "espontanea")
        out.approve(e2)
        with self.assertRaises(SendBlocked):
            out.send(e2)


class Limits(unittest.TestCase):
    def test_daily_limit_5(self):
        s, db, p, g, out, clock = make_env()
        ids = []
        for n in range(1, 7):
            cid, oid, eid = prepared(out, db, p, n)
            out.approve(eid)
            ids.append(eid)
        for eid in ids[:5]:
            out.send(eid)
        with self.assertRaises(LimitReached):
            out.send(ids[5])
        self.assertEqual(out.remaining_quota()["hoje"], 0)
        clock.dt += timedelta(days=1)   # dia seguinte libera
        out.send(ids[5])

    def test_weekly_limit_20(self):
        s, db, p, g, out, clock = make_env()
        sent = 0
        day = datetime(2026, 11, 2, 10, 0)  # segunda
        n = 0
        for d in range(4):                  # 4 dias x 5 = 20
            clock.dt = day + timedelta(days=d)
            for _ in range(5):
                n += 1
                _, _, eid = prepared(out, db, p, n)
                out.approve(eid)
                out.send(eid)
                sent += 1
        clock.dt = day + timedelta(days=4)  # sexta, novo dia mas semana cheia
        _, _, eid = prepared(out, db, p, 99)
        out.approve(eid)
        with self.assertRaises(LimitReached):
            out.send(eid)
        clock.dt = day + timedelta(days=8, hours=1)  # fora da janela de 7 dias
        out.send(eid)
        self.assertEqual(sent, 20)


class FollowUps(unittest.TestCase):
    def test_business_days(self):
        self.assertEqual(add_business_days(date(2026, 11, 20), 1), date(2026, 11, 23))   # sexta -> segunda
        self.assertEqual(add_business_days(date(2026, 11, 23), 7), date(2026, 12, 2))

    def test_followup_timing_single_and_after_reply(self):
        s, db, p, g, out, clock = make_env()
        cid, oid, eid = approved_and_sent(out, db, p)
        with self.assertRaises(OutreachError):            # cedo demais
            out.prepare_followup(eid)
        self.assertEqual(followup_manager.due_followups(db, s, clock.dt.date()), [])
        clock.dt = datetime(2026, 12, 2, 9, 0)
        due = followup_manager.due_followups(db, s, clock.dt.date())
        self.assertEqual([d["id"] for d in due], [eid])
        self.assertEqual(followup_manager.refresh_crm(db, s, clock.dt.date())["follow_up_pendente"], 1)
        self.assertEqual(db.get("opportunities", oid)["crm_status"], "Follow-up pendente")
        fid = out.prepare_followup(eid)
        with self.assertRaises(DuplicateContact):          # no máximo um
            out.prepare_followup(eid)
        out.approve(fid)
        out.send(fid)
        self.assertEqual(followup_manager.due_followups(db, s, date(2027, 1, 1)), [])
        clock.dt = datetime(2026, 12, 15)
        followup_manager.refresh_crm(db, s, clock.dt.date())
        self.assertEqual(db.get("opportunities", oid)["crm_status"], "Sem retorno")

    def test_no_followup_when_reply_exists(self):
        s, db, p, g, out, clock = make_env()
        cid, oid, eid = approved_and_sent(out, db, p)
        g.simulate_reply(db.get("emails", eid)["gmail_thread_id"], "Olá! Vamos agendar uma conversa.")
        self.assertEqual(out.sync_replies(), 1)
        self.assertEqual(db.get("opportunities", oid)["crm_status"], "Resposta recebida")
        clock.dt = datetime(2026, 12, 10)
        self.assertEqual(followup_manager.due_followups(db, s, clock.dt.date()), [])
        with self.assertRaises(OutreachError):
            out.prepare_followup(eid)

    def test_reply_discards_pending_followup(self):
        s, db, p, g, out, clock = make_env()
        cid, oid, eid = approved_and_sent(out, db, p)
        clock.dt = datetime(2026, 12, 2, 9)
        fid = out.prepare_followup(eid)
        out.approve(fid)
        g.simulate_reply(db.get("emails", eid)["gmail_thread_id"], "Obrigado pelo contato.")
        with self.assertRaises(SendBlocked):               # resposta chegou antes do envio
            out.send(fid)
        self.assertEqual(db.get("emails", fid)["status"], "descartado")

    def test_optout_reply_marks_do_not_contact(self):
        s, db, p, g, out, clock = make_env()
        cid, oid, eid = approved_and_sent(out, db, p)
        g.simulate_reply(db.get("emails", eid)["gmail_thread_id"], "Por favor, não envie mais e-mails.")
        out.sync_replies()
        self.assertEqual(db.get("contacts", cid)["do_not_contact"], 1)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM suppression"), 1)

    def test_bounce_is_not_a_reply(self):
        s, db, p, g, out, clock = make_env()
        cid, oid, eid = approved_and_sent(out, db, p)
        g.simulate_reply(db.get("emails", eid)["gmail_thread_id"], "Delivery failed", from_addr="MAILER-DAEMON@google.com")
        self.assertEqual(out.sync_replies(), 0)
        self.assertEqual(db.get("emails", eid)["reply_detected"], 0)
        self.assertEqual(db.get("contacts", cid)["email_status"], "nao_verificado")


class GmailClientTests(unittest.TestCase):
    class _Exec:
        def __init__(self, v): self.v = v
        def execute(self): return self.v

    class Svc:
        def __init__(self, outer):
            self.calls, self.outer = [], outer
        def users(self): return self
        def drafts(self): return self
        def threads(self): return self
        def create(self, userId, body): self.calls.append(("create", body)); return GmailClientTests._Exec({"id": "d1", "message": {"id": "m1", "threadId": "t1"}})
        def update(self, userId, id, body): self.calls.append(("update", id)); return GmailClientTests._Exec({"id": id, "message": {"id": "m1", "threadId": "t1"}})
        def send(self, userId, body): self.calls.append(("send", body)); return GmailClientTests._Exec({"id": "m1", "threadId": "t1"})
        def delete(self, userId, id): self.calls.append(("delete", id)); return GmailClientTests._Exec({})
        def get(self, userId, id, format, metadataHeaders):
            return GmailClientTests._Exec({"messages": [
                {"id": "m1", "labelIds": ["SENT"], "snippet": "oi", "payload": {"headers": [{"name": "From", "value": "Eu <eu@x.com>"}]}},
                {"id": "m2", "labelIds": ["INBOX"], "snippet": "Olá!", "payload": {"headers": [{"name": "From", "value": "Rec <rec@acme.com>"}, {"name": "Date", "value": "hoje"}]}},
                {"id": "m3", "labelIds": ["INBOX"], "snippet": "falha", "payload": {"headers": [{"name": "From", "value": "Mail Delivery <mailer-daemon@google.com>"}]}},
            ]})

    def test_draft_send_and_replies(self):
        svc = self.Svc(self)
        g = GmailClient(svc, sender_email="eu@x.com")
        d = g.create_draft("a@b.com", "Assunto", "Corpo")
        self.assertEqual(d, {"draft_id": "d1", "message_id": "m1", "thread_id": "t1"})
        raw = svc.calls[0][1]["message"]["raw"]
        msg = message_from_bytes(base64.urlsafe_b64decode(raw))
        self.assertEqual((msg["To"], msg["Subject"]), ("a@b.com", "Assunto"))
        self.assertEqual(g.send_draft("d1"), {"message_id": "m1", "thread_id": "t1"})
        replies = g.thread_replies("t1", "eu@x.com")
        self.assertEqual([(r["id"], r["kind"]) for r in replies], [("m2", "reply"), ("m3", "bounce")])

    def test_attachment_in_mime(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(b"%PDF-1.4 x")
        try:
            msg = message_from_bytes(base64.urlsafe_b64decode(build_raw_message("a@b.com", "s", "c", attachment_path=f.name)))
            self.assertEqual([p.get_content_type() for p in msg.walk()][-1], "application/pdf")
            with self.assertRaises(FileNotFoundError):
                build_raw_message("a@b.com", "s", "c", attachment_path="/nao/existe.pdf")
        finally:
            os.unlink(f.name)


class ReportsAndLogs(unittest.TestCase):
    def test_no_invented_stats(self):
        s, db, p, g, out, _ = make_env()
        seed_opp(db, p)
        ov = reporting.overview(db, s)
        self.assertIsNone(ov["taxa_resposta"])
        self.assertEqual((ov["emails_enviados"], ov["respostas_recebidas"]), (0, 0))
        self.assertEqual(ov["vagas_encontradas"], 1)

    def test_response_rate_from_recorded_data(self):
        s, db, p, g, out, _ = make_env()
        ids = [approved_and_sent(out, db, p, n)[2] for n in (1, 2, 3, 4)]
        g.simulate_reply(db.get("emails", ids[0])["gmail_thread_id"], "Olá")
        out.sync_replies()
        self.assertEqual(reporting.response_rate(db, s), 25.0)
        self.assertEqual(reporting.overview(db, s)["respostas_recebidas"], 1)

    def test_secrets_redacted(self):
        self.assertNotIn("ya29.abc123", redact("token ya29.abc123-XYZ usado"))
        self.assertNotIn("sk-ant-secret", redact("key sk-ant-secret-123"))
        self.assertNotIn("hunter2", redact("password=hunter2"))
        self.assertNotIn("abc.def", redact("Authorization: Bearer abc.def"))


class CliSmoke(unittest.TestCase):
    def test_demo_flow_and_send_block(self):
        import cli
        with tempfile.TemporaryDirectory() as d:
            env = {"DB_PATH": os.path.join(d, "t.db"), "GMAIL_MODE": "simulation", "PROFILE_PATH": str(TEST_PROFILE)}
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertEqual(cli.main(["init"]), 0)
                self.assertEqual(cli.main(["seed-demo"]), 0)
                self.assertEqual(cli.main(["status"]), 0)
                self.assertEqual(cli.main(["send", "1"]), 2)   # sem aprovação -> bloqueado
                self.assertEqual(cli.main(["approve", "1"]), 0)
                self.assertEqual(cli.main(["send", "1"]), 0)   # simulado
                self.assertEqual(cli.main(["daily"]), 0)
                self.assertEqual(cli.main(["purge-demo"]), 0)


if __name__ == "__main__":
    unittest.main()
