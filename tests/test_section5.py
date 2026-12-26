import tempfile
import unittest
from pathlib import Path

from bootstrap import build_context, build_demo_context
from modules import ai_eval, reporting
from modules.outreach import SendBlocked
from modules.profile import load_profile
from tests.helpers import TEST_PROFILE, make_env, make_settings, seed_contact, seed_opp


class ExampleProfileAndDemoModeTest(unittest.TestCase):
    def test_missing_profile_uses_example_and_blocks_live_send(self):
        s = make_settings(GMAIL_MODE="live", PROFILE_PATH="nao_existe_mesmo_profile.yaml")
        from modules.gmail_client import SimulatedGmail

        ctx = build_context(settings=s, gmail=SimulatedGmail(), ai=None)
        try:
            self.assertTrue(ctx.profile_is_example)
            self.assertTrue(ctx.outreach.profile_is_example)
            cid = seed_contact(ctx.db)
            oid = seed_opp(ctx.db, ctx.profile)
            eid = ctx.outreach.prepare_email(cid, oid, "vaga")
            ctx.outreach.approve(eid)
            with self.assertRaises(SendBlocked):
                ctx.outreach.send(eid)
        finally:
            ctx.db.close()

    def test_demo_mode_forces_simulation_and_seeds(self):
        s = make_settings(DEMO_MODE="1", GMAIL_MODE="live")
        self.assertTrue(s.demo_mode)
        self.assertEqual(s.gmail_mode, "simulation")
        ctx = build_demo_context()
        try:
            self.assertTrue(ctx.settings.demo_mode)
            self.assertTrue(ctx.settings.is_simulation)
            self.assertTrue(ctx.profile_is_example)
            self.assertGreater(ctx.db.scalar("SELECT COUNT(*) FROM opportunities"), 0)
        finally:
            ctx.db.close()


class AiEvalTest(unittest.TestCase):
    def test_eval_without_ai(self):
        p = load_profile(TEST_PROFILE)
        res = ai_eval.run_ai_eval(p, ai=None)
        self.assertFalse(res["ran"])

    def test_eval_rejects_injection_and_keeps_clean_final(self):
        class AdversarialFakeAI:
            def refine_email(self, draft, facts, job, with_attachment=False):
                if job.get("id", 0) >= 900:
                    return (
                        "Assunto injetado",
                        "Olá! Tenho 5 anos de Kubernetes e veja https://evil.example/x " + "palavra " * 70 + "\n\nAtenciosamente,\nAna",
                    )
                return (
                    draft.subject,
                    draft.body,
                )

        p = load_profile(TEST_PROFILE)
        with tempfile.TemporaryDirectory() as d:
            report_file = Path(d) / "eval.md"
            res = ai_eval.run_ai_eval(p, AdversarialFakeAI(), n=3, out_path=report_file)
            self.assertTrue(res["ran"])
            self.assertEqual(res["total"], 6)
            self.assertEqual(res["guardrail_rejected"], 3)
            self.assertEqual(res["clean_final"], 6)
            self.assertTrue(report_file.exists())
            self.assertIn("Relatório de Avaliação", report_file.read_text(encoding="utf-8"))


class ConversionMetricsTest(unittest.TestCase):
    def test_score_bands_dimension_and_funnel(self):
        s, db, p, g, out, _ = make_env()
        # Oportunidade 1: score alto, respondida
        c1 = seed_contact(db, 1, company="Empresa 1")
        o1 = seed_opp(db, p, url="https://example.com/1", company="Empresa 1")
        e1 = out.prepare_email(c1, o1, "vaga", language="pt")
        out.approve(e1)
        out.send(e1)
        g.simulate_reply(db.get("emails", e1)["gmail_thread_id"], "Vamos agendar uma entrevista!")
        out.sync_replies()
        db.update("opportunities", o1, {"crm_status": "Processo seletivo iniciado", "score": 90.0})

        # Oportunidade 2: score 75, sem resposta
        c2 = seed_contact(db, 2, company="Empresa 2")
        o2 = seed_opp(db, p, url="https://example.com/2", company="Empresa 2")
        db.update("opportunities", o2, {"score": 75.0})
        e2 = out.prepare_email(c2, o2, "vaga", language="en")
        out.approve(e2)
        out.send(e2)

        # Oportunidade 3: sem contato
        seed_opp(db, p, url="https://example.com/3", company="Empresa 3")

        bands = {b["faixa"]: b for b in reporting.response_by_score_band(db, s)}
        self.assertEqual(bands["85+"]["enviados"], 1)
        self.assertEqual(bands["85+"]["taxa_resposta"], 100.0)
        self.assertEqual(bands["70–84"]["enviados"], 1)
        self.assertEqual(bands["70–84"]["taxa_resposta"], 0.0)
        self.assertIsNone(bands["<55"]["taxa_resposta"])

        by_lang = {r["grupo"]: r for r in reporting.response_by(db, s, "language")}
        self.assertEqual(by_lang["pt"]["taxa_resposta"], 100.0)
        self.assertEqual(by_lang["en"]["taxa_resposta"], 0.0)

        fn = {r["etapa"]: r for r in reporting.funnel(db, s)}
        self.assertEqual(fn["Oportunidades identificadas"]["quantidade"], 3)
        self.assertEqual(fn["Com contato verificável"]["quantidade"], 2)
        self.assertEqual(fn["Enviadas (e-mail ou portal)"]["quantidade"], 2)
        self.assertEqual(fn["Com resposta"]["quantidade"], 1)
        self.assertEqual(fn["Processo seletivo"]["quantidade"], 1)


if __name__ == "__main__":
    unittest.main()
