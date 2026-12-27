"""Analisa o currículo em PDF, cruza com profile.yaml e monta a matriz de cargos."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from modules.profile import Profile
from modules.skill_extractor import display_name, extract_skills, normalize


def extract_pdf_text(path: Union[str, Path, io.BytesIO]) -> str:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        return "\n".join((page.extract_text() or "") for page in pdf.pages)


def analyze_text(text: str, profile: Profile) -> dict:
    """Compara o que o PDF diz com o que o profile.yaml declara."""
    in_pdf = extract_skills(text)
    declared = set(profile.skills)
    confirmed = {n for n, s in profile.skills.items() if s.confirmed}
    emails = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    urls = re.findall(r"https?://\S+", text)
    birth = re.search(r"data de nascimento\s*:?\s*([\d/]+)", normalize(text))
    # "apis rest" e afins casam com texto genérico; mostramos só o que o perfil trata como competência
    return {
        "skills_in_pdf": sorted(in_pdf),
        "pdf_skills_missing_in_profile": sorted(s for s in in_pdf if s not in declared and s not in profile.claimable_skills()),
        "profile_skills_not_found_in_pdf": sorted(s for s in confirmed if s not in in_pdf and profile.skills[s].source == "pdf"),
        "unconfirmed_profile_skills": sorted(profile.unconfirmed_skills()),
        "emails_in_pdf": emails,
        "urls_in_pdf": urls,
        "has_birth_date": bool(birth),
        "warnings": (
            (["O PDF contém data de nascimento: ela NÃO é usada nem armazenada pelo sistema."] if birth else [])
            + (["Nenhuma URL de LinkedIn/GitHub extraída do texto do PDF (preencha no profile.yaml)."] if not urls else [])
            + [f"Competência sem confirmação (não usada em e-mails/pontuação): {display_name(s)}" for s in profile.unconfirmed_skills()]
        ),
    }


# (cargo, grupo, obrigatórias, desejáveis)
ROLE_CATALOG: list[tuple[str, str, list[str], list[str]]] = [
    ("Estágio em Análise de Dados", "A", ["python", "pandas", "sql"], ["numpy", "visualizacao de dados", "excel", "power bi"]),
    ("Analista de Dados Júnior", "A", ["sql", "python", "analise de dados"], ["pandas", "visualizacao de dados", "power bi"]),
    ("Estágio em Engenharia de Dados / ETL", "A", ["python", "sql", "etl"], ["pandas", "aws", "airflow", "bancos de dados"]),
    ("Estágio/Júnior em Business Intelligence", "A", ["sql", "visualizacao de dados"], ["power bi", "tableau", "excel", "python"]),
    ("Estágio em Desenvolvimento Python / Backend", "B", ["python", "apis rest", "git"], ["fastapi", "bancos de dados", "docker", "sql"]),
    ("Desenvolvedor Python Júnior", "B", ["python", "apis rest", "sql"], ["fastapi", "git", "docker"]),
    ("Estágio em Automação e Integração de Sistemas", "B", ["python", "automacao", "apis rest"], ["integracao de sistemas", "sql", "pandas"]),
    ("Estágio em Desenvolvimento Mobile (React Native)", "B", ["react native", "typescript", "git"], ["apis rest", "javascript", "mobile"]),
    ("Estágio em Desenvolvimento de Software / Full Stack", "B", ["git", "apis rest", "bancos de dados"], ["typescript", "python", "react", "docker"]),
    ("Estágio em Data Science / Machine Learning", "D", ["python", "pandas", "machine learning"], ["scikit-learn", "numpy", "sql", "visualizacao de dados"]),
    ("Estágio em QA / Analista de Testes Júnior", "C", ["git", "apis rest"], ["python", "testes automatizados", "postman", "scrum"]),
]


@dataclass
class RoleFit:
    title: str
    group: str
    fit: float
    strengths: list[str]
    gaps: list[str]


def _mean_cov(profile: Profile, skills: list[str]) -> float:
    return sum(profile.coverage(s) for s in skills) / len(skills) if skills else 0.0


def role_matrix(profile: Profile) -> list[RoleFit]:
    out = []
    for title, group, req, nice in ROLE_CATALOG:
        fit = 100 * (0.7 * _mean_cov(profile, req) + 0.3 * _mean_cov(profile, nice))
        strengths = [display_name(s) for s in req + nice if profile.coverage(s) >= 0.6]
        gaps = [display_name(s) for s in req + nice if profile.coverage(s) == 0]
        out.append(RoleFit(title, group, round(fit, 1), strengths, gaps))
    return sorted(out, key=lambda r: r.fit, reverse=True)


def skill_gaps(profile: Profile, top_n: int = 10) -> list[tuple[str, int]]:
    """Competências ausentes mais recorrentes nos cargos do catálogo."""
    counts: dict[str, int] = {}
    for _, _, req, nice in ROLE_CATALOG:
        for s in req + nice:
            if profile.coverage(s) == 0:
                counts[s] = counts.get(s, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    return [(display_name(s), n) for s, n in ranked[:top_n]]


def market_gaps(db, min_score: float = 0, only_passing: bool = True,
                include_demo: bool = True, top_n: int = 15) -> list[tuple[str, int, float]]:
    """Lacunas mais frequentes nas vagas REAIS salvas no banco (a partir de missing_json)."""
    import json

    clauses = ["score >= ?"]
    params: list = [min_score]
    if only_passing:
        clauses.append("passes_filters = 1")
    if not include_demo:
        clauses.append("is_demo = 0")
    rows = db.query(f"SELECT missing_json FROM opportunities WHERE {' AND '.join(clauses)}", params)
    total = len(rows)
    if not total:
        return []
    counts: dict[str, int] = {}
    for r in rows:
        try:
            missing = json.loads(r.get("missing_json") or "[]")
        except (TypeError, ValueError):
            missing = []
        for s in set(missing):
            counts[s] = counts.get(s, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [(display_name(s), n, round(100.0 * n / total, 1)) for s, n in ranked[:top_n]]


def format_report(profile: Profile, pdf_text: Optional[str] = None) -> str:
    lines = ["=== MATRIZ DE CARGOS (ordenada por aderência) ==="]
    for i, r in enumerate(role_matrix(profile), 1):
        lines.append(f"{i:>2}. [{r.group}] {r.title}  -> {r.fit}/100")
        lines.append(f"     pontos fortes: {', '.join(r.strengths) or '-'}")
        lines.append(f"     lacunas:       {', '.join(r.gaps) or '-'}")
    lines.append("\n=== LACUNAS MAIS RECORRENTES ===")
    lines += [f"- {name} (aparece em {n} cargos)" for name, n in skill_gaps(profile)]
    if pdf_text is not None:
        rep = analyze_text(pdf_text, profile)
        lines.append("\n=== CONFERÊNCIA PDF x profile.yaml ===")
        lines.append(f"Competências reconhecidas no PDF: {', '.join(rep['skills_in_pdf'])}")
        lines.append(f"No PDF e fora do profile.yaml: {rep['pdf_skills_missing_in_profile'] or '-'}")
        lines.append(f"No profile.yaml (origem pdf) mas não detectadas no PDF: {rep['profile_skills_not_found_in_pdf'] or '-'}")
        lines += [f"AVISO: {w}" for w in rep["warnings"]]
    return "\n".join(lines)
