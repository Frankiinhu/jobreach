"""Carrega profile.yaml e responde "o que eu realmente posso afirmar?"."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

LEVEL_WEIGHT = {
    "pratica_profissional": 1.0,
    "pratica_projeto": 0.85,
    "familiaridade": 0.6,
    "academico": 0.4,
}
LEVEL_LABEL = {
    "pratica_profissional": "prática profissional",
    "pratica_projeto": "prática em projetos",
    "familiaridade": "familiaridade",
    "academico": "base acadêmica",
}

# competência do perfil -> [(competência coberta, fator)]
IMPLIES: dict[str, list[tuple[str, float]]] = {
    "sql": [("bancos de dados", 1.0)],
    "postgresql": [("sql", 0.9), ("bancos de dados", 1.0)],
    "supabase": [("postgresql", 0.9), ("bancos de dados", 0.9)],
    "mongodb": [("bancos de dados", 1.0)],
    "couchdb": [("bancos de dados", 1.0)],
    "fastapi": [("apis rest", 1.0)],
    "scikit-learn": [("machine learning", 1.0)],
    "typescript": [("javascript", 0.9)],
    "react native": [("javascript", 0.8), ("mobile", 1.0)],
    "expo": [("mobile", 1.0)],
    "pandas": [("analise de dados", 0.9)],
    "plotly": [("visualizacao de dados", 1.0)],
    "scrum": [("metodologias ageis", 1.0)],
    "kanban": [("metodologias ageis", 1.0)],
}


@dataclass(frozen=True)
class Skill:
    name: str
    level: str
    source: str
    confirmed: bool
    evidence: str = ""

    @property
    def weight(self) -> float:
        return LEVEL_WEIGHT.get(self.level, 0.0) if self.confirmed else 0.0


class Profile:
    def __init__(self, data: dict):
        self.data = data
        self.skills: dict[str, Skill] = {}
        for s in data.get("skills", []):
            sk = Skill(
                name=s["name"], level=s.get("level", "familiaridade"), source=s.get("source", ""),
                confirmed=bool(s.get("confirmed", False)), evidence=s.get("evidence", ""),
            )
            self.skills[sk.name] = sk
        self._coverage = self._build_coverage()

    def _build_coverage(self) -> dict[str, tuple[float, str]]:
        cov: dict[str, tuple[float, str]] = {}

        def put(name: str, w: float, level: str):
            if w > cov.get(name, (0.0, ""))[0]:
                cov[name] = (w, level)

        for sk in self.skills.values():
            if not sk.confirmed:
                continue
            put(sk.name, sk.weight, sk.level)
            for implied, factor in IMPLIES.get(sk.name, []):
                put(implied, sk.weight * factor, sk.level)
        return cov

    # -- consultas de competências ----------------------------------------
    def coverage(self, skill: str) -> float:
        return self._coverage.get(skill, (0.0, ""))[0]

    def level_of(self, skill: str) -> Optional[str]:
        return self._coverage.get(skill, (0.0, None))[1]

    def can_claim(self, skill: str) -> bool:
        return self.coverage(skill) > 0

    def claimable_skills(self) -> set[str]:
        return set(self._coverage)

    def unconfirmed_skills(self) -> list[str]:
        return [n for n, s in self.skills.items() if not s.confirmed]

    # -- identidade -------------------------------------------------------
    @property
    def identity(self) -> dict:
        return self.data.get("identity", {})

    @property
    def full_name(self) -> str:
        return self.identity.get("full_name", "")

    @property
    def projects(self) -> list[dict]:
        return self.data.get("projects", [])

    @property
    def preferences(self) -> dict:
        return self.data.get("preferences", {})

    @property
    def education(self) -> dict:
        return self.data.get("education", {})

    @property
    def email_settings(self) -> dict:
        return self.data.get("email", {})

    def project(self, project_id: str) -> Optional[dict]:
        return next((p for p in self.projects if p.get("id") == project_id), None)

    def project_tags(self) -> set[str]:
        return {t for p in self.projects for t in p.get("tags", [])}

    def missing_identity_fields(self) -> list[str]:
        required = ["full_name", "email"]
        optional_but_useful = ["linkedin_url", "github_url"]
        return [f for f in required + optional_but_useful if not str(self.identity.get(f, "")).strip()]


def load_profile(path: str | Path) -> Profile:
    with open(path, "r", encoding="utf-8") as fh:
        return Profile(yaml.safe_load(fh))
