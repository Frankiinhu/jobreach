"""Testes de regressão para bugs e consolidações realizadas na refatoração."""
import unittest
from datetime import date
from types import SimpleNamespace

from database.db import Database
from integrations.job_sources.base import BoardJobSource, normalize_workplace
from modules import reporting
from modules.application_kit import build_kit
from modules.company_research import PoliteFetcher
from modules.job_search import ingest, read_csv_text
from modules.posting_checker import check_postings
from modules.profile import Profile, load_profile
from tests.helpers import TEST_PROFILE, make_env, seed_contact, seed_opp


class RefactoringRegressionTests(unittest.TestCase):
    def test_build_kit_without_python_never_claims_python(self):
        profile = Profile({
            "identity": {"full_name": "Bia Design", "email": "bia@example.com"},
            "education": {"degree": "Design Digital", "institution": "Uni Exemplo", "short": "Design Digital"},
            "evidence": {"A": {"pt": "Criei protótipos e fluxos de interface em projetos acadêmicos."}},
            "skills": [],
        })
        opp = {"id": 1, "title": "Estágio em Produto", "company": "Acme", "area": "A", "language": "pt"}
        kit = build_kit(profile, opp)
        self.assertEqual(kit.errors, [])
        self.assertNotIn("python", kit.linkedin_note.lower())
        self.assertNotIn("python", kit.linkedin_message.lower())
        for ans in kit.form_answers.values():
            self.assertNotIn("python", ans.lower())

    def test_read_csv_text_supports_comma_and_semicolon(self):
        comma_csv = "cargo,empresa,local\nEstágio Dados,Acme,Recife\n"
        semi_csv = "cargo;empresa;local\nEstágio Dados;Acme;Recife\n"
        self.assertEqual(read_csv_text(comma_csv), [{"title": "Estágio Dados", "company": "Acme", "location": "Recife", "url": "", "description": "", "salary_text": "", "modality": ""}])
        self.assertEqual(read_csv_text(semi_csv), read_csv_text(comma_csv))

    def test_check_postings_distinguishes_timeout_number_from_http_410(self):
        db, p = Database(), load_profile(TEST_PROFILE)
        ingest(db, p, [
            {"title": "Vaga Timeout", "company": "A", "location": "Recife", "url": "https://t.com/1", "description": "Python"},
            {"title": "Vaga 410", "company": "B", "location": "Recife", "url": "https://t.com/2", "description": "Python"},
        ], "test")

        class GoneError(Exception):
            response = SimpleNamespace(status_code=410)

        def fake_get(url: str):
            if url.endswith("/robots.txt"):
                return ""
            if url.endswith("/1"):
                raise TimeoutError("request timed out after 4040ms")
            raise GoneError("Gone")

        fetcher = PoliteFetcher("bot", fake_get, delay=0)
        stats = check_postings(db, fetcher, today=date(2026, 12, 27))
        self.assertEqual(stats["erros"], 1)
        self.assertEqual(stats["encerradas"], 1)

    def test_pending_emails_and_overview_separate_simulated_and_demo(self):
        s_sim, db, p, g, out_sim, _ = make_env(mode="simulation")
        c_real = seed_contact(db, 1, company="Real Co")
        o_real = seed_opp(db, p, url="https://real.example/1", company="Real Co")
        out_sim.prepare_email(c_real, o_real, "vaga")

        c_demo = seed_contact(db, 2, company="Demo Co", is_demo=True)
        o_demo = seed_opp(db, p, url="https://demo.example/2", company="Demo Co")
        db.update("opportunities", o_demo, {"is_demo": 1})
        out_sim.prepare_email(c_demo, o_demo, "vaga")

        self.assertEqual(len(out_sim.pending_emails(include_demo=True)), 2)
        self.assertEqual(len(out_sim.pending_emails(include_demo=False)), 1)
        self.assertEqual(reporting.overview(db, s_sim, include_demo=False)["emails_preparados"], 1)

        s_live = SimpleNamespace(is_simulation=False)
        self.assertEqual(reporting.overview(db, s_live, include_demo=True)["emails_preparados"], 0)

    def test_top_companies_respects_order_and_demo_filter(self):
        db, p = Database(), load_profile(TEST_PROFILE)
        ingest(db, p, [
            {"title": "Estágio em Dados", "company": "Alpha", "location": "Recife", "description": "Python Pandas SQL"},
            {"title": "Estágio em Dados", "company": "BetaDemo", "location": "Recife", "description": "Python Pandas SQL"},
        ], "test")
        rows = db.query("SELECT id, company FROM opportunities")
        for r in rows:
            if r["company"] == "Alpha":
                db.update("opportunities", r["id"], {"score": 72.0})
            else:
                db.update("opportunities", r["id"], {"score": 95.0, "is_demo": 1})

        all_top = reporting.top_companies(db, include_demo=True)
        self.assertEqual(all_top[0]["company"], "BetaDemo")
        real_top = reporting.top_companies(db, include_demo=False)
        self.assertEqual([r["company"] for r in real_top], ["Alpha"])

    def test_normalize_workplace_and_board_job_source(self):
        self.assertEqual(normalize_workplace("remote"), "remota")
        self.assertEqual(normalize_workplace("Hybrid"), "híbrida")
        self.assertEqual(normalize_workplace("on-site"), "presencial")
        self.assertEqual(normalize_workplace("OnSite"), "presencial")
        self.assertEqual(normalize_workplace(None), "")
        src = BoardJobSource([{"name": "X", "token": "x"}], http=object())
        self.assertTrue(src.title_filter("Qualquer vaga"))


if __name__ == "__main__":
    unittest.main()
