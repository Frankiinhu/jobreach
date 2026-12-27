import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from bootstrap import AppContext
from database.db import Database
from modules import health, jobs_runner
from modules.gmail_client import SimulatedGmail
from modules.outreach import Outreach
from modules.profile import Profile, load_profile
from tests.helpers import TEST_PROFILE, make_settings, seed_contact, seed_opp


class JobsRunnerAndReloadTest(unittest.TestCase):
    def test_fetch_all_without_sources(self):
        s = make_settings(WATCHLIST_PATH="nao_existe_watchlist.yaml")
        db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
        ctx = AppContext(s, db, p, g, Outreach(db, s, p, g))
        lines = jobs_runner.fetch_all(ctx)
        self.assertTrue(any("Nenhuma fonte configurada" in ln for ln in lines))

    def test_fetch_all_with_mocked_source(self):
        class FakeSrc:
            name = "fake"

            def fetch(self):
                return [{"title": "Estágio em Dados", "company": "Acme", "location": "Recife", "description": "Python"}]

        s = make_settings()
        db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
        ctx = AppContext(s, db, p, g, Outreach(db, s, p, g))
        with mock.patch("modules.jobs_runner.build_sources", return_value=[FakeSrc()]):
            lines = jobs_runner.fetch_all(ctx)
        self.assertTrue(any("[fake] 1 novas" in ln for ln in lines))

    def test_run_daily_skips_demo_urls_and_never_sends(self):
        s = make_settings(WATCHLIST_PATH="nao_existe_watchlist.yaml")
        db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
        ctx = AppContext(s, db, p, g, Outreach(db, s, p, g))
        cid = seed_contact(db)
        oid = seed_opp(db, p)
        eid = ctx.outreach.prepare_email(cid, oid, "vaga")
        ctx.outreach.approve(eid)

        with mock.patch("modules.jobs_runner.build_fetcher") as bf:
            bf.return_value = mock.Mock(get_optional=mock.Mock(return_value="<html>ok</html>"))
            lines = jobs_runner.run_daily(ctx, check_urls=True)
        self.assertEqual(g.sent, [])
        self.assertTrue(any("CRM:" in ln for ln in lines))
        self.assertTrue(any("Cota restante:" in ln for ln in lines))

    def test_reload_profile_updates_context_and_outreach(self):
        s = make_settings()
        db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
        out = Outreach(db, s, p, g, profile_is_example=True)
        ctx = AppContext(s, db, p, g, out, profile_is_example=True)
        new_p = Profile({"identity": {"full_name": "Nova Pessoa", "email": "n@example.com"}, "skills": []})
        ctx.reload_profile(new_p)
        self.assertEqual(ctx.profile.full_name, "Nova Pessoa")
        self.assertEqual(ctx.outreach.profile.full_name, "Nova Pessoa")
        self.assertFalse(ctx.profile_is_example)
        self.assertFalse(ctx.outreach.profile_is_example)


class PreviewCheckTest(unittest.TestCase):
    def test_preview_check_does_not_raise(self):
        s = make_settings()
        db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
        out = Outreach(db, s, p, g)
        cid = seed_contact(db)
        oid = seed_opp(db, p)
        eid = out.prepare_email(cid, oid, "vaga")
        rep_bad = out.preview_check(eid, "Assunto", "Tenho 5 anos de Kubernetes e veja http://evil.example")
        self.assertFalse(rep_bad.ok)
        self.assertTrue(len(rep_bad.errors) >= 2)
        em = db.get("emails", eid)
        assert em is not None
        rep_ok = out.preview_check(eid, em["subject"], em["body"])
        self.assertTrue(rep_ok.ok, rep_ok.errors)


class HealthChecksTest(unittest.TestCase):
    def test_health_warns_example_old_token_and_missing_attachment(self):
        with tempfile.TemporaryDirectory() as d:
            secret = Path(d) / "client_secret.json"
            secret.write_text("{}", encoding="utf-8")
            token = Path(d) / "token.json"
            token.write_text("{}", encoding="utf-8")
            old_ts = time.time() - (7.5 * 86400)
            os.utime(token, (old_ts, old_ts))

            s = make_settings(
                GMAIL_MODE="drafts",
                GOOGLE_CLIENT_SECRET_FILE=str(secret),
                GOOGLE_TOKEN_FILE=str(token),
                RESUME_ATTACHMENT_PATH=str(Path(d) / "inexistente.pdf"),
                WATCHLIST_PATH=str(Path(d) / "no_wl.yaml"),
            )
            db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
            ctx = AppContext(s, db, p, g, Outreach(db, s, p, g, profile_is_example=True), profile_is_example=True)
            checks = {c.name: c for c in health.run_checks(ctx)}

            self.assertEqual(checks["Perfil"].level, "warn")
            self.assertIn("profile.example.yaml", checks["Perfil"].detail)
            self.assertEqual(checks["Credenciais Gmail"].level, "warn")
            self.assertIn("7 dias", checks["Credenciais Gmail"].detail)
            self.assertEqual(checks["Anexos de currículo"].level, "error")
            self.assertEqual(checks["Fontes de vagas"].level, "warn")
            self.assertIn("erro", health.summary_badge(list(checks.values())))

    def test_health_call_ai_ping(self):
        class FakeAI:
            model = "fake-1"

            def complete_json(self, system, user):
                return {"pong": True}

        s = make_settings(AI_PROVIDER="openai_compat", AI_BASE_URL="http://x", AI_MODEL="fake-1")
        db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
        ctx = AppContext(s, db, p, g, Outreach(db, s, p, g), ai=FakeAI())
        checks = {c.name: c for c in health.run_checks(ctx, call_ai=True)}
        self.assertEqual(checks["Provedor de IA"].level, "ok")
        self.assertIn("conexão OK", checks["Provedor de IA"].detail)


if __name__ == "__main__":
    unittest.main()
