"""Onboarding: gera rascunho de profile.yaml a partir de texto de currículo e sugere queries."""
from __future__ import annotations

import copy
import json
import re

from modules.profile import Profile
from modules.resume_analyzer import role_matrix
from modules.skill_extractor import extract_skills, normalize

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_PHONE_RE = re.compile(r"(?:\+?55\s*)?\(?\d{2}\)?\s*9?\d{4}[-.\s]?\d{4}")
_URL_RE = re.compile(r"https?://[^\s,;)>\]]+")
_EDU_RE = re.compile(r"\b(bacharelado|graduacao|tecnologo|universidade|faculdade|instituto federal|licenciatura)\b")
_LANG_RE = re.compile(
    r"\b(ingles|english|espanhol|spanish)\b[^.\n]{0,30}\b(a1|a2|b1|b2|c1|c2|basico|intermediario|avancado|fluente|basic|intermediate|advanced|fluent)\b"
)
_BIRTH_RE = re.compile(r"data de nascimento|nascimento\s*:|birth\s*date", re.I)

_AI_SYSTEM = (
    "Você extrai um rascunho estruturado de perfil profissional em português a partir do texto de um currículo. "
    "REGRAS: use SOMENTE fatos presentes no currículo; NUNCA inclua data de nascimento; "
    "marque TODAS as skills com confirmed: false; não invente tecnologias, números ou experiências. "
    'Responda APENAS com JSON contendo chaves: identity {full_name, location, email, phone, linkedin_url, github_url, portfolio_url}, '
    "summary, education {degree, institution, short, status}, languages [{name, level}], skills [{name, level, evidence}]."
)


def _deterministic_draft(text: str) -> dict:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    safe_lines = [ln for ln in lines if not _BIRTH_RE.search(ln)]
    safe_text = "\n".join(safe_lines)

    full_name = ""
    for ln in safe_lines[:5]:
        if "@" not in ln and "http" not in ln.lower() and not re.search(r"\d{4}", ln) and len(ln) <= 80:
            full_name = ln
            break

    emails = _EMAIL_RE.findall(safe_text)
    phones = _PHONE_RE.findall(safe_text)
    urls = _URL_RE.findall(safe_text)
    linkedin = next((u for u in urls if "linkedin.com" in u.lower()), "")
    github = next((u for u in urls if "github.com" in u.lower()), "")
    portfolio = next((u for u in urls if u not in (linkedin, github)), "")

    degree, institution = "", ""
    for ln in safe_lines:
        nln = normalize(ln)
        if _EDU_RE.search(nln):
            if not degree and any(k in nln for k in ("bacharelado", "graduacao", "tecnologo", "licenciatura")):
                degree = ln
            elif not institution and any(k in nln for k in ("universidade", "faculdade", "instituto federal")):
                institution = ln

    languages = []
    seen_langs = set()
    for m in _LANG_RE.finditer(normalize(safe_text)):
        raw_lang, lvl = m.group(1), m.group(2)
        lang_name = "Inglês" if raw_lang in ("ingles", "english") else "Espanhol"
        if lang_name not in seen_langs:
            seen_langs.add(lang_name)
            languages.append({"name": lang_name, "level": lvl.upper() if len(lvl) == 2 else lvl.capitalize()})

    skills = [
        {"name": s, "level": "familiaridade", "source": "pdf", "confirmed": False, "evidence": "detectado no PDF — revise"}
        for s in sorted(extract_skills(safe_text))
    ]

    return {
        "identity": {
            "full_name": full_name,
            "location": "",
            "email": emails[0] if emails else "",
            "phone": phones[0].strip() if phones else "",
            "linkedin_url": linkedin,
            "github_url": github,
            "portfolio_url": portfolio,
        },
        "summary": "",
        "education": {
            "degree": degree,
            "institution": institution,
            "short": degree or institution,
            "status": "cursando",
            "expected_completion": "",
            "include_graduation_in_email": True,
        },
        "experience": [],
        "projects": [],
        "pitch": {
            "pt": {"degree_phrase": "", "short_intro": "", "languages_sentence": ""},
            "en": {"degree_phrase": "", "short_intro": "", "languages_sentence": ""},
        },
        "evidence": {
            "default": {"pt": "", "en": ""},
        },
        "guardrails": {"forbidden_claims": []},
        "skills": skills,
        "languages": languages,
        "certifications": [],
        "preferences": {
            "accept_modalities": ["remota", "híbrida", "presencial"],
            "accept_locations": [],
            "remote_anywhere_in_brazil": True,
            "blocked_seniority": ["sênior"],
        },
        "email": {"include_phone": False, "include_graduation": True},
    }


def _sanitize_ai_draft(base: dict, ai_data: dict, pdf_skills: set[str]) -> dict:
    out = copy.deepcopy(base)
    if isinstance(ai_data.get("identity"), dict):
        for k in out["identity"]:
            val = ai_data["identity"].get(k)
            if isinstance(val, str) and val.strip():
                out["identity"][k] = val.strip()
    if isinstance(ai_data.get("summary"), str) and ai_data["summary"].strip():
        out["summary"] = ai_data["summary"].strip()
    if isinstance(ai_data.get("education"), dict):
        for k in ("degree", "institution", "short", "status"):
            val = ai_data["education"].get(k)
            if isinstance(val, str) and val.strip():
                out["education"][k] = val.strip()
    if isinstance(ai_data.get("languages"), list) and ai_data["languages"]:
        cleaned_langs = []
        for item in ai_data["languages"]:
            if isinstance(item, dict) and item.get("name"):
                cleaned_langs.append({"name": str(item["name"]), "level": str(item.get("level", ""))})
        if cleaned_langs:
            out["languages"] = cleaned_langs

    # Nunca confia em skills fora do texto do PDF e sempre força confirmed: false
    if isinstance(ai_data.get("skills"), list):
        valid_levels = {"pratica_profissional", "pratica_projeto", "familiaridade", "academico"}
        cleaned_skills = []
        seen = set()
        for item in ai_data["skills"]:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            name = normalize(str(item["name"])).strip()
            if name not in pdf_skills or name in seen:
                continue
            seen.add(name)
            lvl = str(item.get("level", "familiaridade"))
            if lvl not in valid_levels:
                lvl = "familiaridade"
            cleaned_skills.append({
                "name": name,
                "level": lvl,
                "source": "pdf",
                "confirmed": False,
                "evidence": str(item.get("evidence") or "detectado no PDF — revise"),
            })
        if cleaned_skills:
            out["skills"] = cleaned_skills
    return out


def draft_profile_from_text(text: str, ai=None) -> dict:
    """Gera rascunho de perfil a partir do texto do PDF. Nunca inclui data de nascimento."""
    base = _deterministic_draft(text)
    if ai is None:
        return base
    safe_text = "\n".join(ln for ln in (text or "").splitlines() if not _BIRTH_RE.search(ln))
    pdf_skills = extract_skills(safe_text)
    try:
        user = f"CURRICULO:\n{json.dumps(safe_text[:12000], ensure_ascii=False)}"
        data = ai.complete_json(_AI_SYSTEM, user)
        if isinstance(data, dict) and data:
            return _sanitize_ai_draft(base, data, pdf_skills)
    except Exception:
        return base
    return base


def _simplify_role_title(title: str) -> str:
    t = re.sub(r"\([^)]*\)", "", title)
    t = t.split("/")[0]
    return re.sub(r"\s+", " ", t).strip()


def suggest_queries(profile: Profile, n: int = 6) -> list[str]:
    """Sugere queries de busca a partir dos cargos com maior aderência na role_matrix."""
    out: list[str] = []
    seen = set()
    for r in role_matrix(profile):
        q = _simplify_role_title(r.title)
        key = normalize(q)
        if q and key not in seen:
            seen.add(key)
            out.append(q)
        if len(out) >= n:
            break
    return out


def apply_queries_to_watchlist(watchlist: dict, queries: list[str]) -> dict:
    """Preenche queries em adzuna, remotive e github.search_terms se existirem no watchlist."""
    wl = copy.deepcopy(watchlist or {})
    if isinstance(wl.get("adzuna"), dict):
        wl["adzuna"]["queries"] = list(queries)
    if isinstance(wl.get("remotive"), dict):
        wl["remotive"]["queries"] = list(queries)
    if isinstance(wl.get("github"), list):
        for entry in wl["github"]:
            if isinstance(entry, dict) and "search_terms" in entry:
                entry["search_terms"] = list(queries)
    return wl
