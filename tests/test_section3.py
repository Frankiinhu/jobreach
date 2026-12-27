import base64
import os
import tempfile
import unittest
from datetime import date
from email import message_from_bytes
from unittest import mock

from modules import email_checks, followup_manager
from modules.application_kit import build_kit
from modules.email_generator import generate_email
from modules.gmail_client import build_raw_message, classify_message
from modules.guardrails import validate_email
from modules.holidays_br import br_holidays, easter_sunday
from modules.outreach import ContactNotSendable
from modules.profile import Profile, load_profile
from tests.helpers import TEST_PROFILE, make_env, seed_contact, seed_opp


class ApplicationKitTest(unittest.TestCase):
    def test_kit_limits_ats_and_guardrails(self):
        p = load_profile(TEST_PROFILE)
        opp = {
            "id": 1, "title": "Estágio em Dados", "company": "Acme", "area": "A", "language": "pt",
            "matched_json": [{"skill": "python", "level": "pratica_profissional"}, {"skill": "sql", "level": "pratica_projeto"}],
            "requirements_json": ["python", "sql", "power bi", "pandas"],
        }
        kit = build_kit(p, opp, resume_text="Experiência com Python e SQL.")
        self.assertLessEqual(len(kit.linkedin_note), 300)
        self.assertLessEqual(len(kit.linkedin_message), 800)
        self.assertEqual(len(kit.form_answers), 3)
        self.assertEqual(kit.errors, [])
        self.assertIn("Python", kit.ats["na_vaga_e_no_curriculo"])
        self.assertIn("Pandas", kit.ats["no_perfil_mas_fora_do_curriculo"])
        self.assertIn("power bi", kit.ats["lacunas"])


class GuardrailsAndEmailTest(unittest.TestCase):
    def test_blocks_external_links_and_emails(self):
        p = load_profile(TEST_PROFILE)
        r = validate_email("Oi", "Veja http://evil.example/payload", p, kind="followup")
        self.assertFalse(r.ok)
        self.assertTrue(any("link/e-mail" in e for e in r.errors))

        r2 = validate_email("Oi", "Me chame em outro@estranho.com", p, kind="followup")
        self.assertFalse(r2.ok)

        ok = validate_email("Oi", f"Meu perfil: {p.identity['linkedin_url']}", p, kind="followup")
        self.assertTrue(ok.ok, ok.errors)

    def test_email_generator_requires_evidence_if_missing(self):
        p = Profile({
            "identity": {"full_name": "Fulano", "email": "f@example.com"},
            "education": {"degree": "Computação", "institution": "Uni"},
            "skills": [],
        })
        with self.assertRaises(ValueError):
            generate_email(p, {"name": "", "company": "X"}, {"title": "Dev", "area": "A"}, "vaga", "pt")

    def test_multipart_html_and_plain(self):
        raw = build_raw_message("a@b.com", "Assunto", "Olá\nVisite https://example.com\nContato: a@b.com")
        msg = message_from_bytes(base64.urlsafe_b64decode(raw))
        types = [part.get_content_type() for part in msg.walk()]
        self.assertIn("text/plain", types)
        self.assertIn("text/html", types)
        html_part_raw = next(part.get_payload(decode=True) for part in msg.walk() if part.get_content_type() == "text/html")
        assert isinstance(html_part_raw, bytes)
        html_part = html_part_raw.decode("utf-8")
        self.assertIn('<a href="https://example.com">', html_part)
        self.assertIn("<br>", html_part)


class AreaAttachmentTest(unittest.TestCase):
    def test_area_attachment_fallback(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as fa, \
                tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as fd:
            fa.write(b"%PDF-1.4 A")
            fd.write(b"%PDF-1.4 D")
        try:
            s, db, p, g, out, _ = make_env(
                RESUME_ATTACHMENT_PATH=fd.name,
                RESUME_ATTACHMENT_PATH_A=fa.name,
            )
            self.assertEqual(out.attachment_for("A"), fa.name)
            self.assertEqual(out.attachment_for("B"), fd.name)
            cid = seed_contact(db)
            oid = seed_opp(db, p)
            eid = out.prepare_email(cid, oid, "vaga")
            self.assertEqual(db.get("emails", eid)["attachment_path"], fa.name)
        finally:
            os.unlink(fa.name)
            os.unlink(fd.name)


class HolidaysTest(unittest.TestCase):
    def test_easter_2026_and_christmas_crossing(self):
        self.assertEqual(easter_sunday(2026), date(2026, 4, 5))
        hols = br_holidays(2026)
        self.assertIn(date(2026, 4, 3), hols)   # Sexta-feira Santa
        self.assertIn(date(2026, 6, 4), hols)   # Corpus Christi
        self.assertIn(date(2026, 12, 25), hols) # Natal
        due = followup_manager.followup_due_date("2026-12-23T10:00:00", 7)
        # Pula 25/12 e 01/01 (e finais de semana)
        self.assertGreater(due, date(2027, 1, 1))
        self.assertEqual(due, date(2027, 1, 5))


class ReplyClassificationTest(unittest.TestCase):
    def test_classify_message_variants(self):
        self.assertEqual(classify_message("mailer-daemon@google.com", "Failure", ""), "bounce")
        self.assertEqual(classify_message("rh@x.com", "Resposta automática", "", {"Auto-Submitted": "auto-replied"}), "auto_reply")
        self.assertEqual(classify_message("rh@x.com", "Re: vaga", "Não me envie mais e-mails"), "opt_out")
        self.assertEqual(classify_message("rh@x.com", "Re: vaga", "Vamos agendar uma entrevista?"), "positive")
        self.assertEqual(classify_message("rh@x.com", "Re: vaga", "Infelizmente não seguiremos."), "negative")
        self.assertEqual(classify_message("rh@x.com", "Re: vaga", "Recebemos seu e-mail, obrigado."), "reply")

    def test_auto_reply_does_not_cancel_followup(self):
        s, db, p, g, out, clock = make_env()
        cid = seed_contact(db)
        oid = seed_opp(db, p)
        eid = out.prepare_email(cid, oid, "vaga")
        out.approve(eid)
        out.send(eid)
        tid = db.get("emails", eid)["gmail_thread_id"]
        g.simulate_reply(tid, "Estou ausente até segunda.", subject="Out of office", headers={"Auto-Submitted": "auto-replied"})
        self.assertEqual(out.sync_replies(), 0)
        self.assertEqual(db.get("emails", eid)["reply_detected"], 0)
        # Resposta positiva depois deve ser detectada e classificada
        g.simulate_reply(tid, "Vamos agendar uma entrevista na terça!")
        self.assertEqual(out.sync_replies(), 1)
        self.assertEqual(db.get("emails", eid)["reply_kind"], "positive")
        self.assertIn("agendar", db.get("opportunities", oid)["next_action"].lower())


class MxCheckTest(unittest.TestCase):
    def test_has_mx_and_blocks_in_non_simulation(self):
        class NXDOMAIN(Exception):
            pass

        email_checks.has_mx.cache_clear()
        with mock.patch.object(email_checks, "_default_resolve_mx", return_value=[object()]):
            self.assertTrue(email_checks.has_mx("valido.com"))
        email_checks.has_mx.cache_clear()
        with mock.patch.object(email_checks, "_default_resolve_mx", side_effect=NXDOMAIN()):
            self.assertFalse(email_checks.has_mx("sem-mx.invalid"))
        email_checks.has_mx.cache_clear()
        with mock.patch.object(email_checks, "_default_resolve_mx", side_effect=ImportError()):
            self.assertIsNone(email_checks.has_mx("qualquer.com"))

        # Em modo live, False bloqueia approve()
        s, db, p, g, out, _ = make_env(mode="live")
        cid = seed_contact(db)
        oid = seed_opp(db, p)
        eid = out.prepare_email(cid, oid, "vaga")
        with mock.patch("modules.outreach.has_mx", return_value=False):
            with self.assertRaises(ContactNotSendable):
                out.approve(eid)


if __name__ == "__main__":
    unittest.main()
