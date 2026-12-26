import json
import sqlite3
import unittest
from datetime import date

from database.db import Database
from database.models import SCHEMA
from integrations.job_sources import build_sources
from integrations.job_sources.ashby import AshbySource
from integrations.job_sources.github_issues import GitHubIssuesSource
from integrations.job_sources.remotive import RemotiveSource
from integrations.job_sources.smartrecruiters import SmartRecruitersSource
from modules.company_research import PoliteFetcher, RobotsDisallowed
from modules.job_import import import_from_url, parse_job_page
from modules.job_search import ingest, is_relevant_title
from modules.posting_checker import check_postings
from modules.profile import load_profile
from modules.profile_builder import apply_queries_to_watchlist, draft_profile_from_text, suggest_queries
from modules.resume_analyzer import market_gaps
from modules.skill_extractor import extract_skills
from tests.helpers import TEST_PROFILE, make_settings


class FakeHttpHeaders:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get_json(self, url, params=None, headers=None):
        self.calls.append((url, params, headers))
        return self.routes[url]


class MigrationsTest(unittest.TestCase):
    def test_v1_database_migrates_to_v2(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "v1.db")
            conn = sqlite3.connect(p)
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
            conn.close()

            with Database(p) as db:
                opp_cols = {r["name"] for r in db.query("PRAGMA table_info(opportunities)")}
                em_cols = {r["name"] for r in db.query("PRAGMA table_info(emails)")}
                self.assertIn("highlight_projects_json", opp_cols)
                self.assertIn("posting_checked_at", opp_cols)
                self.assertIn("reply_kind", em_cols)
                self.assertGreaterEqual(db.scalar("PRAGMA user_version"), 2)


class ProfileBuilderTest(unittest.TestCase):
    SAMPLE = (
        "Maria Silva\n"
        "maria.silva@example.com | (81) 99999-8888\n"
        "https://linkedin.com/in/maria-silva https://github.com/maria\n"
        "Data de nascimento: 01/01/2000\n"
        "Bacharelado em Sistemas de Informação\n"
        "Universidade Federal Exemplo\n"
        "Skills: Python, Pandas, SQL, FastAPI\n"
        "Inglês C1\n"
    )

    def test_deterministic_draft_and_no_birth_date(self):
        draft = draft_profile_from_text(self.SAMPLE)
        self.assertEqual(draft["identity"]["full_name"], "Maria Silva")
        self.assertEqual(draft["identity"]["email"], "maria.silva@example.com")
        self.assertIn("linkedin.com", draft["identity"]["linkedin_url"])
        self.assertIn("github.com", draft["identity"]["github_url"])
        self.assertNotIn("01/01/2000", json.dumps(draft))
        self.assertTrue(draft["skills"])
        self.assertTrue(all(not s["confirmed"] for s in draft["skills"]))
        self.assertEqual(draft["languages"][0]["name"], "Inglês")

    def test_ai_draft_sanitizes_hallucinated_skills(self):
        class FakeAI:
            def complete_json(self, system, user):
                return {
                    "skills": [
                        {"name": "python", "level": "pratica_projeto", "evidence": "ok"},
                        {"name": "kubernetes", "level": "pratica_profissional", "evidence": "alucinada"},
                    ]
                }

        draft = draft_profile_from_text(self.SAMPLE, ai=FakeAI())
        names = [s["name"] for s in draft["skills"]]
        self.assertIn("python", names)
        self.assertNotIn("kubernetes", names)
        self.assertTrue(all(not s["confirmed"] for s in draft["skills"]))

    def test_suggest_queries_and_apply(self):
        p = load_profile(TEST_PROFILE)
        qs = suggest_queries(p, n=4)
        self.assertEqual(len(qs), 4)
        self.assertTrue(all("/" not in q and "(" not in q for q in qs))
        wl = apply_queries_to_watchlist(
            {"adzuna": {"queries": []}, "remotive": {"queries": []}, "github": [{"repo": "x/y", "search_terms": []}]},
            qs,
        )
        self.assertEqual(wl["adzuna"]["queries"], qs)
        self.assertEqual(wl["remotive"]["queries"], qs)
        self.assertEqual(wl["github"][0]["search_terms"], qs)


class NewSourcesTest(unittest.TestCase):
    def test_github_issues_source(self):
        http = FakeHttpHeaders({
            "https://api.github.com/repos/backend-br/vagas/issues": [
                {"title": "[Remoto] Desenvolvedor Python Júnior @ Acme", "html_url": "https://gh/1", "body": "Python e SQL"},
                {"title": "[Remoto] PR ignorado", "html_url": "https://gh/2", "body": "", "pull_request": {}},
                {"title": "[SP] Senior Java Developer @ Big", "html_url": "https://gh/3", "body": "Java"},
            ]
        })
        src = GitHubIssuesSource([{"repo": "backend-br/vagas"}], http, token="tok123", title_filter=is_relevant_title)
        jobs = list(src.fetch())
        self.assertEqual(len(jobs), 1)
        self.assertEqual((jobs[0]["title"], jobs[0]["company"], jobs[0]["location"]), ("Desenvolvedor Python Júnior", "Acme", "Remoto"))
        self.assertEqual(http.calls[0][2]["Authorization"], "Bearer tok123")

    def test_ashby_source(self):
        http = FakeHttpHeaders({
            "https://api.ashbyhq.com/posting-api/job-board/acme": {
                "jobs": [
                    {
                        "title": "Data Science Intern",
                        "location": "Remote",
                        "jobUrl": "https://jobs.ashbyhq.com/acme/1",
                        "descriptionHtml": "<p>Python and SQL</p>",
                        "isRemote": True,
                        "workplaceType": "Remote",
                    }
                ]
            }
        })
        jobs = list(AshbySource([{"name": "Acme", "token": "acme"}], http, is_relevant_title).fetch())
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["modality"], "remota")
        self.assertIn("Python", jobs[0]["description"])

    def test_smartrecruiters_source(self):
        http = FakeHttpHeaders({
            "https://api.smartrecruiters.com/v1/companies/acme/postings": {
                "content": [
                    {"id": "10", "name": "Estágio em Dados", "location": {"city": "Recife", "region": "PE", "remote": True}},
                    {"id": "11", "name": "Senior Architect", "location": {"city": "SP", "region": "SP", "remote": False}},
                ]
            },
            "https://api.smartrecruiters.com/v1/companies/acme/postings/10": {
                "postingUrl": "https://jobs.smartrecruiters.com/acme/10",
                "jobAd": {"sections": {"jobDescription": {"text": "<p>Python</p>"}, "qualifications": {"text": "<p>SQL</p>"}}},
            },
        })
        jobs = list(SmartRecruitersSource([{"name": "Acme", "token": "acme"}], http, is_relevant_title).fetch())
        self.assertEqual(len(jobs), 1)
        self.assertEqual((jobs[0]["location"], jobs[0]["modality"]), ("Recife, PE", "remota"))
        self.assertIn("SQL", jobs[0]["description"])

    def test_remotive_source(self):
        http = FakeHttpHeaders({
            "https://remotive.com/api/remote-jobs": {
                "jobs": [
                    {"title": "Junior Python Developer", "company_name": "RemoteCo", "candidate_required_location": "Worldwide",
                     "url": "https://remotive.com/1", "description": "<p>FastAPI</p>"}
                ]
            }
        })
        jobs = list(RemotiveSource(http, ["python junior"], title_filter=is_relevant_title).fetch())
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["modality"], "remota")

    def test_build_sources_registers_all(self):
        s = make_settings(GITHUB_TOKEN="t")
        wl = {
            "ashby": [{"name": "A", "token": "a"}],
            "smartrecruiters": [{"name": "S", "token": "s"}],
            "github": [{"repo": "backend-br/vagas"}],
            "remotive": {"enabled": True, "queries": ["python"]},
        }
        names = [x.name for x in build_sources(s, wl, http=FakeHttpHeaders({}))]
        self.assertEqual(set(names), {"ashby", "smartrecruiters", "github_issues", "remotive"})


class JobImportAndNegationTest(unittest.TestCase):
    def test_parse_json_ld_job_posting(self):
        html = '''
        <html><head><script type="application/ld+json">
        {"@graph": [{"@type": "JobPosting", "title": "Estágio Python",
          "hiringOrganization": {"name": "Tech SA"},
          "jobLocation": {"address": {"addressLocality": "Recife", "addressRegion": "PE"}},
          "jobLocationType": "TELECOMMUTE",
          "description": "<p>Requisitos: Python e SQL.</p>"}]}
        </script></head></html>
        '''
        parsed = parse_job_page(html, "https://example.com/v/1")
        self.assertEqual(parsed["title"], "Estágio Python")
        self.assertEqual(parsed["company"], "Tech SA")
        self.assertEqual(parsed["modality"], "remota")
        self.assertIn("Python", parsed["description"])

    def test_import_from_url_respects_robots(self):
        pages = {"https://blocked.com/robots.txt": "User-agent: *\nDisallow: /"}
        fetcher = PoliteFetcher("bot", lambda u: pages.get(u), delay=0)
        db, p = Database(), load_profile(TEST_PROFILE)
        with self.assertRaises(RobotsDisallowed):
            import_from_url(db, p, fetcher, "https://blocked.com/job/1")

    def test_negation_in_extract_skills(self):
        self.assertNotIn("docker", extract_skills("Não é necessário conhecimento em Docker."))
        self.assertIn("docker", extract_skills("Docker obrigatório."))
        self.assertIn("docker", extract_skills("Não exigimos Kubernetes. Experiência com Docker é necessária."))


class MarketGapsAndPostingCheckerTest(unittest.TestCase):
    def test_market_gaps(self):
        db, p = Database(), load_profile(TEST_PROFILE)
        ingest(db, p, [
            {"title": "Estágio em Dados", "company": "A", "location": "Recife", "description": "Python, SQL, Power BI, Docker"},
            {"title": "Estágio Backend", "company": "B", "location": "Recife", "description": "Python, Docker"},
        ], "test")
        gaps = dict((k, (c, pct)) for k, c, pct in market_gaps(db))
        self.assertEqual(gaps["docker"], (2, 100.0))
        self.assertEqual(gaps["power bi"], (1, 50.0))

    def test_check_postings(self):
        db, p = Database(), load_profile(TEST_PROFILE)
        ingest(db, p, [
            {"title": "Vaga Ativa", "company": "A", "location": "Recife", "url": "https://ok.com/1", "description": "Python"},
            {"title": "Vaga 404", "company": "B", "location": "Recife", "url": "https://ok.com/404", "description": "Python"},
            {"title": "Vaga Fechada", "company": "C", "location": "Recife", "url": "https://ok.com/closed", "description": "Python"},
            {"title": "Vaga Robots", "company": "D", "location": "Recife", "url": "https://deny.com/1", "description": "Python"},
        ], "test")
        pages = {
            "https://ok.com/robots.txt": "",
            "https://ok.com/1": "<html>Candidatar-se</html>",
            "https://ok.com/404": None,
            "https://ok.com/closed": "<html>Esta vaga foi encerrada.</html>",
            "https://deny.com/robots.txt": "User-agent: *\nDisallow: /",
        }
        fetcher = PoliteFetcher("bot", lambda u: pages.get(u), delay=0)
        stats = check_postings(db, fetcher, today=date(2026, 12, 26))
        self.assertEqual(stats["ativas"], 1)
        self.assertEqual(stats["encerradas"], 2)
        self.assertEqual(stats["bloqueadas_robots"], 1)


if __name__ == "__main__":
    unittest.main()
