"""Testes do re-ranking semântico local e da migração de schema v3."""
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from database.db import Database
from database.models import SCHEMA
from modules.job_matcher import SENIORITY_CAP
from modules.job_search import ingest
from modules.profile import load_profile
from modules.semantic_reranker import (
    OllamaEmbedder,
    TfidfLocalEmbedder,
    build_embedder,
    combine_scores,
    cosine_similarity,
    profile_to_text,
    rerank_list,
    rerank_opportunities,
)
from tests.helpers import TEST_PROFILE, make_settings


class SemanticRerankerTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(TEST_PROFILE)

    def test_profile_to_text_excludes_unconfirmed_skills(self):
        text = profile_to_text(self.profile).lower()
        self.assertIn("python", text)
        self.assertIn("pandas", text)
        self.assertNotIn("redis", text)
        # 'react' isolado não deve entrar (apenas 'react native' está confirmado)
        self.assertNotIn("competências: react,", text)

    def test_tfidf_ranks_data_job_above_unrelated_job(self):
        embedder = TfidfLocalEmbedder()
        opps = [
            {
                "id": 1,
                "title": "Estágio em Análise de Dados",
                "description": "Python, Pandas, SQL, ETL, visualização de dados e Machine Learning com Scikit-Learn.",
                "score": 80.0,
                "seniority": "estágio",
            },
            {
                "id": 2,
                "title": "Assistente de Vendas e Contabilidade",
                "description": "Fechamento de caixa, notas fiscais, prospecção telefônica e controle de estoque.",
                "score": 80.0,
                "seniority": "desconhecido",
            },
        ]
        ranked = rerank_list(self.profile, opps, embedder, weight=0.25)
        self.assertEqual(ranked[0]["id"], 1)
        self.assertGreater(ranked[0]["semantic_score"], ranked[1]["semantic_score"])
        self.assertGreater(ranked[0]["combined_score"], ranked[1]["combined_score"])

    def test_combine_scores_preserves_seniority_cap_and_clamps_weight(self):
        self.assertEqual(combine_scores(54.0, 100.0, 0.35, seniority="sênior"), float(SENIORITY_CAP))
        self.assertEqual(combine_scores(50.0, 100.0, 0.40, seniority="pleno"), float(SENIORITY_CAP))
        # Clamp de peso acima de 0.40 -> tratado como 0.40
        self.assertEqual(combine_scores(60.0, 100.0, 0.90, seniority="estágio"), 76.0)
        # Clamp de peso negativo -> tratado como 0.0
        self.assertEqual(combine_scores(60.0, 100.0, -0.5, seniority="estágio"), 60.0)
        self.assertEqual(cosine_similarity([0.0, 0.0], [1.0, 2.0]), 0.0)

    def test_ollama_embedder_with_fake_post(self):
        calls = []

        def fake_post(url, json=None, timeout=None):
            calls.append((url, json))
            return {"embeddings": [[1.0, 0.0], [0.8, 0.6]]}

        emb = OllamaEmbedder("http://localhost:11434/", "nomic-embed-text", http_post=fake_post)
        vecs = emb.embed(["perfil", "vaga"])
        self.assertEqual(len(vecs), 2)
        self.assertEqual(calls[0][0], "http://localhost:11434/api/embed")
        self.assertEqual(calls[0][1]["model"], "nomic-embed-text")

    def test_build_embedder_modes_and_auto_fallback(self):
        self.assertIsNone(build_embedder(make_settings(SEMANTIC_BACKEND="none")))
        self.assertIsInstance(build_embedder(make_settings(SEMANTIC_BACKEND="tfidf")), TfidfLocalEmbedder)
        with mock.patch("modules.semantic_reranker.FastEmbedEmbedder", side_effect=ImportError("no fastembed")), \
                mock.patch("modules.semantic_reranker.SentenceTransformersEmbedder", side_effect=ImportError("no st")):
            emb = build_embedder(make_settings(SEMANTIC_BACKEND="auto"))
            self.assertIsInstance(emb, TfidfLocalEmbedder)

    def test_migration_v1_to_v3_and_persist_scores(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "v1.db")
            conn = sqlite3.connect(p)
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
            conn.close()

            with Database(p) as db:
                cols = {r["name"] for r in db.query("PRAGMA table_info(opportunities)")}
                self.assertIn("semantic_score", cols)
                self.assertIn("combined_score", cols)
                self.assertGreaterEqual(db.scalar("PRAGMA user_version"), 3)
                ingest(db, self.profile, [
                    {"title": "Estágio em Dados", "company": "Acme", "location": "Recife", "description": "Python, Pandas e SQL"},
                    {"title": "Estágio em Backend", "company": "Beta", "location": "Recife", "description": "Python e FastAPI"},
                ], "test")
                stats = rerank_opportunities(db, self.profile, TfidfLocalEmbedder(), weight=0.20)
                self.assertEqual(stats["atualizadas"], 2)
                self.assertEqual(stats["backend"], "tfidf")
                rows = db.query("SELECT semantic_score, combined_score FROM opportunities")
                self.assertTrue(all(r["semantic_score"] is not None and r["combined_score"] is not None for r in rows))


if __name__ == "__main__":
    unittest.main()
