import json
import unittest

from modules.guardrails import validate_email
from modules.job_matcher import label_for, score_opportunity
from modules.job_search import canonical_url, ingest, is_relevant_title
from modules.profile import load_profile
from modules.skill_extractor import classify_area, detect_language, detect_modality, detect_seniority, extract_skills
from database.db import Database
from tests.helpers import make_settings


class SkillExtraction(unittest.TestCase):
    def test_extracts_and_disambiguates(self):
        s = extract_skills("Requisitos: Python, Pandas, SQL e React Native. Conhecimento de NoSQL")
        self.assertTrue({"python", "pandas", "sql", "react native"} <= s)
        self.assertNotIn("react", s)           # 'React Native' não é 'React'
        s2 = extract_skills("Experiência com React e Node.js; JavaScript")
        self.assertTrue({"react", "node", "javascript"} <= s2)
        self.assertNotIn("java", extract_skills("JavaScript apenas"))  # \bjava\b não casa JavaScript
        self.assertNotIn("sql", extract_skills("MongoDB e NoSQL"))

    def test_accents_and_case(self):
        self.assertIn("automacao", extract_skills("Automação de processos"))
        self.assertIn("python", extract_skills("PYTHON"))

    def test_seniority_area_language_modality(self):
        self.assertEqual(detect_seniority("Estágio em Dados")[0], "estágio")
        self.assertEqual(detect_seniority("Analista Sênior")[0], "sênior")
        self.assertEqual(detect_seniority("Desenvolvedor", "Exigimos 5 anos de experiência em Java")[0], "sênior")
        self.assertEqual(classify_area("QA Intern"), "C")
        self.assertEqual(classify_area("Data Science Intern"), "D")
        self.assertEqual(classify_area("Estágio em Dados"), "A")
        self.assertEqual(classify_area("Desenvolvedor Python Júnior"), "B")
        self.assertEqual(classify_area("Estágio em Marketing"), "X")
        self.assertEqual(detect_language("We are looking for a developer with experience"), "en")
        self.assertEqual(detect_language("Buscamos uma pessoa com experiência em dados"), "pt")
        self.assertEqual(detect_modality("Modelo híbrido, 2 dias remotos"), "híbrida")


class Matching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = load_profile("profile.yaml")

    def test_excellent_entry_level_data_job(self):
        r = score_opportunity({"title": "Estágio em Análise de Dados", "location": "Recife, PE",
                               "description": "Cursando Sistemas de Informação. Python, Pandas e SQL. Diferencial: Power BI. Mentoria e efetivação."}, self.p)
        self.assertGreaterEqual(r.score, 85)
        self.assertEqual(r.label, "Excelente compatibilidade")
        self.assertEqual(r.area, "A")
        self.assertIn("power bi", r.missing)
        self.assertEqual(set(r.breakdown), {'tecnica','senioridade','experiencias','academica','transferencia','ingles','crescimento'})

    def test_senior_is_capped_and_filtered(self):
        r = score_opportunity({"title": "Desenvolvedor Python Sênior", "location": "Remoto",
                               "description": "Python, FastAPI, SQL, Git, APIs REST. 6 anos de experiência."}, self.p)
        self.assertLessEqual(r.score, 54)
        self.assertEqual(r.label, "Baixa prioridade")
        self.assertFalse(r.passes_filters)

    def test_unconfirmed_skills_do_not_count(self):
        self.assertEqual(self.p.coverage("redis"), 0)
        self.assertEqual(self.p.coverage("react"), 0)
        self.assertGreater(self.p.coverage("react native"), 0)
        self.assertGreater(self.p.coverage("bancos de dados"), 0)  # implícito por SQL/Postgres

    def test_location_filter(self):
        r = score_opportunity({"title": "Estágio em Dados", "location": "São Paulo, SP", "modality": "presencial",
                               "description": "Python e SQL"}, self.p)
        self.assertFalse(r.passes_filters)
        r2 = score_opportunity({"title": "Estágio em Dados", "location": "São Paulo, SP", "modality": "remota",
                                "description": "Python e SQL remoto"}, self.p)
        self.assertTrue(r2.passes_filters)

    def test_weights_sum_and_labels(self):
        from modules.job_matcher import WEIGHTS
        self.assertAlmostEqual(sum(WEIGHTS.values()), 1.0)
        self.assertEqual([label_for(x) for x in (90, 75, 60, 10)],
                         ["Excelente compatibilidade", "Boa compatibilidade",
                          "Oportunidade interessante, mas com lacunas", "Baixa prioridade"])

    def test_score_is_deterministic(self):
        job = {"title": "Junior Data Analyst", "description": "Python SQL Excel", "location": "Remote"}
        self.assertEqual(score_opportunity(job, self.p).score, score_opportunity(job, self.p).score)


class Dedup(unittest.TestCase):
    def test_duplicates_by_url_and_key(self):
        p, db = load_profile("profile.yaml"), Database()
        job = {"title": "Estágio em Dados", "company": "Acme Ltda", "location": "Recife", "url": "https://x.com/v/1?utm_source=a",
               "description": "Python"}
        self.assertEqual(ingest(db, p, [job], "t").new, 1)
        same_url = {**job, "title": "Outro título", "url": "https://X.com/v/1/"}
        same_key = {**job, "company": "ACME", "url": "https://x.com/v/999"}
        rep = ingest(db, p, [same_url, same_key], "t")
        self.assertEqual((rep.new, rep.duplicates), (0, 2))
        self.assertEqual(canonical_url("https://X.com/a/?utm_x=1&id=2#f"), "https://x.com/a?id=2")

    def test_only_relevant_filter(self):
        self.assertFalse(is_relevant_title("Senior Data Engineer"))
        self.assertFalse(is_relevant_title("Estágio em Marketing"))
        self.assertTrue(is_relevant_title("Estágio em Engenharia de Dados"))


class Settings(unittest.TestCase):
    def test_limits_cannot_exceed_ceilings(self):
        s = make_settings(MAX_EMAILS_PER_DAY="50", MAX_EMAILS_PER_WEEK="500")
        self.assertEqual((s.max_per_day, s.max_per_week), (5, 20))
        s2 = make_settings(MAX_EMAILS_PER_DAY="2")
        self.assertEqual(s2.max_per_day, 2)

    def test_invalid_mode_falls_back_to_simulation(self):
        self.assertEqual(make_settings(GMAIL_MODE="yolo").gmail_mode, "simulation")


if __name__ == "__main__":
    unittest.main()
