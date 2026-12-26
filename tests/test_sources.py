import unittest

from database.db import Database
from integrations.job_sources import build_sources
from integrations.job_sources.adzuna import AdzunaSource
from integrations.job_sources.base import html_to_text
from integrations.job_sources.greenhouse import GreenhouseSource
from integrations.job_sources.lever import LeverSource
from modules.job_search import import_pasted, ingest, is_relevant_title, read_csv_jobs
from modules.profile import load_profile
from tests.helpers import TEST_PROFILE, make_settings


class FakeHttp:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get_json(self, url, params=None, headers=None):
        self.calls.append((url, params))
        return self.routes[url]


GH = "https://boards-api.greenhouse.io/v1/boards/acme"


class Sources(unittest.TestCase):
    def test_greenhouse_fetches_details_only_for_relevant_titles(self):
        http = FakeHttp({
            f"{GH}/jobs": {"jobs": [
                {"id": 1, "title": "Estágio em Dados", "location": {"name": "Recife"}, "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1"},
                {"id": 2, "title": "Senior Data Engineer", "location": {"name": "Remote"}, "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/2"},
                {"id": 3, "title": "Marketing Intern", "location": {"name": "SP"}, "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/3"}]},
            f"{GH}/jobs/1": {"content": "&lt;p&gt;Requisitos: Python e SQL&lt;/p&gt;"},
        })
        jobs = list(GreenhouseSource([{"name": "Acme", "token": "acme"}], http, is_relevant_title).fetch())
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["description"], "Requisitos: Python e SQL")
        self.assertEqual(len(http.calls), 2)   # lista + 1 detalhe (as outras vagas foram filtradas antes)

    def test_lever(self):
        http = FakeHttp({"https://api.lever.co/v0/postings/acme": [
            {"text": "Junior Python Developer", "categories": {"location": "Remote"}, "hostedUrl": "https://jobs.lever.co/acme/1",
             "descriptionPlain": "Python", "lists": [{"text": "Requirements", "content": "<li>FastAPI</li>"}], "workplaceType": "remote"}]})
        job = list(LeverSource([{"name": "Acme", "token": "acme"}], http).fetch())[0]
        self.assertEqual((job["modality"], job["company"]), ("remota", "Acme"))
        self.assertIn("FastAPI", job["description"])

    def test_adzuna_respects_call_budget(self):
        url = "https://api.adzuna.com/v1/api/jobs/br/search/1"
        http = FakeHttp({url: {"results": [{"title": "Estágio Python", "company": {"display_name": "Zeta"},
                                            "location": {"display_name": "Recife"}, "redirect_url": "https://adzuna.com/x",
                                            "description": "Python", "salary_min": 1500, "salary_max": 1800}]}})
        src = AdzunaSource("id", "key", http, ["q1", "q2", "q3"], where="Recife", max_calls=2)
        jobs = list(src.fetch())
        self.assertEqual(len(http.calls), 2)
        self.assertEqual(jobs[0]["salary_text"], "1500-1800")
        self.assertEqual(http.calls[0][1]["where"], "Recife")

    def test_build_sources_requires_keys_and_flags(self):
        s = make_settings()
        self.assertEqual(build_sources(s, {"adzuna": {"enabled": True, "queries": ["x"]}}), [])
        s2 = make_settings(ADZUNA_APP_ID="a", ADZUNA_APP_KEY="b")
        self.assertEqual([x.name for x in build_sources(s2, {"adzuna": {"enabled": True, "queries": ["x"]}})], ["adzuna"])
        self.assertEqual([x.name for x in build_sources(s, {"greenhouse": [{"name": "A", "token": "a"}]})], ["greenhouse"])

    def test_html_to_text(self):
        self.assertEqual(html_to_text("&lt;p&gt;A&amp;nbsp;B&lt;/p&gt;&lt;li&gt;C&lt;/li&gt;"), "A B\nC")

    def test_csv_and_paste_import(self):
        import os
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write("Cargo,Empresa,Local,Link,Descrição\nEstágio em Dados,Acme,Recife,https://a.com/1,Python e Pandas\n")
        try:
            db, p = Database(), load_profile(TEST_PROFILE)
            rows = read_csv_jobs(f.name)
            self.assertEqual(rows[0]["company"], "Acme")
            self.assertEqual(ingest(db, p, rows, "csv").new, 1)
            self.assertEqual(ingest(db, p, rows, "csv").duplicates, 1)
            self.assertEqual(import_pasted(db, p, "QA Intern", "Beta", "Postman and REST APIs").new, 1)
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
