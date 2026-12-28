"""Pontuação de compatibilidade 0-100 (determinística, explicável)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from modules.profile import LEVEL_LABEL, Profile
from modules.skill_extractor import (
    ADJACENT,
    TOOL_LIKE,
    classify_area,
    detect_language,
    detect_modality,
    detect_seniority,
    display_name,
    job_skill_sets,
    normalize,
)

WEIGHTS = {
    "tecnica": 0.30, "senioridade": 0.20, "experiencias": 0.15, "academica": 0.10,
    "transferencia": 0.10, "ingles": 0.05, "crescimento": 0.10,
}
CRITERIA_LABELS = {
    "tecnica": "Compatibilidade técnica", "senioridade": "Senioridade", "experiencias": "Experiências e projetos",
    "academica": "Compatibilidade acadêmica", "transferencia": "Transferência de competências",
    "ingles": "Inglês e comunicação", "crescimento": "Potencial de crescimento",
}
SENIORITY_BASE = {"estágio": 100, "trainee": 100, "júnior": 90, "desconhecido": 60, "pleno": 25, "sênior": 0}
SENIORITY_CAP = 54  # vaga pleno/sênior nunca passa de "baixa prioridade"

_THEMES = {
    "automacao": r"\bautoma\w*|\brpa\b|\bscripts?\b",
    "etl": r"\betl\b|pipelines? de dados|data pipelines?|extracao|integracao de dados",
    "analise de dados": r"analise de dados|data analysis|analytics|\bbi\b|relatorios?",
    "integracao de sistemas": r"integra[cç]\w+|\bapis?\b",
    "visualizacao de dados": r"dashboards?|visualiza\w+",
    "mobile": r"\bmobile\b|aplicativos?|\bapp\b",
    "machine learning": r"machine learning|\bmodelos? (?:preditivos?|de ml)|\bia\b|inteligencia artificial",
    "bancos de dados": r"bancos? de dados|\bdatabases?\b",
}
_GROWTH = r"treinamento|mentoria|mentor|plano de carreira|efetivacao|programa de estagio|trainee|academy|aprendizado|desenvolvimento profissional|crescimento|capacitacao|learning"
_STUDENT = r"cursando|graduando|estudante|universitari|ensino superior em andamento|graduacao em andamento"
_AREA_OK = r"sistemas de informacao|ciencia da computacao|engenharia de (?:software|computacao)|tecnologia da informacao|\bti\b|areas? (?:correlatas?|afins)|analise e desenvolvimento de sistemas|computacao"
_DEGREE_DONE = r"(?:ensino superior|graduacao|formacao superior|bacharelado)[^.\n]{0,40}\b(?:completo|completa|concluid[oa])"


def label_for(score: float) -> str:
    if score >= 85:
        return "Excelente compatibilidade"
    if score >= 70:
        return "Boa compatibilidade"
    if score >= 55:
        return "Oportunidade interessante, mas com lacunas"
    return "Baixa prioridade"


@dataclass
class ScoreResult:
    score: float
    label: str
    breakdown: dict[str, float]
    matched: list[dict] = field(default_factory=list)   # [{"skill","level"}]
    missing: list[str] = field(default_factory=list)
    required: list[str] = field(default_factory=list)
    highlight_projects: list[str] = field(default_factory=list)
    justification: str = ""
    passes_filters: bool = True
    filter_reason: str = ""
    area: str = "X"
    seniority: str = "desconhecido"
    modality: str = "desconhecida"
    language: str = "pt"

    def db_fields(self) -> dict:
        return {
            "score": self.score, "score_label": self.label,
            "score_breakdown_json": json.dumps(self.breakdown, ensure_ascii=False),
            "matched_json": json.dumps(self.matched, ensure_ascii=False),
            "missing_json": json.dumps(self.missing, ensure_ascii=False),
            "requirements_json": json.dumps(self.required, ensure_ascii=False),
            "highlight_projects_json": json.dumps(self.highlight_projects, ensure_ascii=False),
            "justification": self.justification,
            "passes_filters": int(self.passes_filters), "filter_reason": self.filter_reason,
            "area": self.area, "seniority": self.seniority, "modality": self.modality, "language": self.language,
        }


def _technical(profile: Profile, required: set[str], preferred: set[str]):
    weights = {**dict.fromkeys(required, 1.0), **dict.fromkeys(preferred, 0.5)}
    if not weights:
        return 35.0, [], []
    total = sum(weights.values())
    got = sum(w * profile.coverage(s) for s, w in weights.items())
    matched = [{"skill": s, "level": profile.level_of(s)} for s in sorted(weights) if profile.coverage(s) > 0]
    missing = [s for s in sorted(required) if profile.coverage(s) == 0] + [
        s for s in sorted(preferred) if profile.coverage(s) == 0
    ]
    return 100 * got / total, matched, missing


def _seniority(title: str, text: str) -> tuple[float, str]:
    label, years = detect_seniority(title, text)
    score = float(SENIORITY_BASE[label])
    if label in ("desconhecido", "júnior") and years is not None:
        if years >= 5:
            score = min(score, 5)
        elif years >= 3:
            score = min(score, 25)
        elif years == 2:
            score = min(score, 60)
    if label in ("desconhecido", "júnior") and re.search(_STUDENT, normalize(text)):
        score = min(100.0, score + 5)
    return score, label


def _experience(profile: Profile, job_tags: set[str]):
    if not job_tags:
        return 40.0, []
    tags_by_project = {p["id"]: set(p.get("tags", [])) for p in profile.projects}
    hits = job_tags & profile.project_tags()
    best = [pid for pid, tags in tags_by_project.items() if tags & job_tags]
    best.sort(key=lambda pid: len(tags_by_project[pid] & job_tags), reverse=True)
    return min(100.0, 25 + 25 * len(hits)) if hits else 20.0, best


def _academic(text: str) -> float:
    t = normalize(text)
    if re.search(_STUDENT, t) or re.search(_AREA_OK, t):
        return 100.0
    if re.search(_DEGREE_DONE, t):
        return 35.0
    return 70.0


def _transfer(profile: Profile, required: set[str], preferred: set[str]) -> float:
    gaps = [s for s in required | preferred if profile.coverage(s) == 0]
    if not (required | preferred):
        return 50.0
    if not gaps:
        return 100.0
    vals = []
    for g in gaps:
        adj = ADJACENT.get(g, [])
        best = max((profile.coverage(a) for a in adj), default=0.0)
        if best >= 0.6:
            vals.append(0.8)
        elif best > 0:
            vals.append(0.55)
        elif g in TOOL_LIKE:
            vals.append(0.4)
        else:
            vals.append(0.15)
    return 100 * sum(vals) / len(vals)


def _english(text: str, language: str) -> float:
    if language == "en" or re.search(r"\bingles\b|\benglish\b", normalize(text)):
        return 100.0
    return 60.0


def _growth(text: str) -> float:
    t = normalize(text)
    hits = len(set(re.findall(_GROWTH, t)))
    score = 50 + 15 * hits + (20 if "efetivacao" in t else 0)
    return float(min(100, score))


def check_filters(profile: Profile, location: str, modality: str, seniority: str) -> tuple[bool, str]:
    prefs = profile.preferences
    if seniority in prefs.get("blocked_seniority", []):
        return False, f"senioridade bloqueada ({seniority})"
    if modality != "desconhecida" and modality not in prefs.get("accept_modalities", []):
        return False, f"modalidade fora da preferência ({modality})"
    if modality in ("presencial", "híbrida"):
        loc = normalize(location)
        accepted = prefs.get("accept_locations", [])
        if loc and accepted and not any(re.search(rf"\b{re.escape(a)}\b", loc) for a in accepted):
            return False, f"localização fora das preferências ({location})"
    return True, ""


def score_opportunity(opp: dict, profile: Profile) -> ScoreResult:
    title = opp.get("title") or ""
    desc = opp.get("description") or ""
    full = f"{title}\n{desc}"
    location = opp.get("location") or ""

    required, preferred = job_skill_sets(title, desc)
    language = opp.get("language") or detect_language(full)
    modality = opp.get("modality")
    if not modality or modality == "desconhecida":
        modality = detect_modality(f"{location} {full}")
    area = classify_area(title, desc)

    tech, matched, missing = _technical(profile, required, preferred)
    sen, seniority = _seniority(title, desc)
    job_tags = (required | preferred) | {
        theme for theme, pat in _THEMES.items() if re.search(pat, normalize(full))
    }
    exp, best_projects = _experience(profile, job_tags)
    breakdown = {
        "tecnica": tech, "senioridade": sen, "experiencias": exp, "academica": _academic(full),
        "transferencia": _transfer(profile, required, preferred), "ingles": _english(full, language),
        "crescimento": _growth(full),
    }
    breakdown = {k: round(v, 1) for k, v in breakdown.items()}
    score = sum(WEIGHTS[k] * v for k, v in breakdown.items())
    capped = False
    if sen <= 25 and score > SENIORITY_CAP:
        score, capped = SENIORITY_CAP, True
    score = round(score, 1)

    ok, reason = check_filters(profile, location, modality, seniority)
    projects = [p["name"] for pid in best_projects if (p := profile.project(pid)) is not None]

    parts = [f"Técnica {breakdown['tecnica']:.0f}/100"]
    if matched:
        parts.append("coincidem " + ", ".join(
            f"{display_name(m['skill'])} ({LEVEL_LABEL.get(m['level'], m['level'])})" for m in matched[:6]))
    if missing:
        parts.append("ausentes: " + ", ".join(display_name(s) for s in missing[:6]))
    just = "; ".join(parts) + f". Senioridade detectada: {seniority} ({breakdown['senioridade']:.0f}/100)"
    if capped:
        just += f" — nota limitada a {SENIORITY_CAP} por exigir nível acima do perfil"
    if projects:
        just += ". Projetos aplicáveis: " + "; ".join(projects[:2])
    just += "."

    return ScoreResult(
        score=score, label=label_for(score), breakdown=breakdown, matched=matched, missing=missing,
        required=sorted(required | preferred), highlight_projects=best_projects, justification=just,
        passes_filters=ok, filter_reason=reason, area=area, seniority=seniority, modality=modality, language=language,
    )
