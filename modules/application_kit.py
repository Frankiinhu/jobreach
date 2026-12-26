"""Kit de candidatura assistida para vagas sem e-mail verificável."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

from modules.email_generator import resolve_evidence
from modules.guardrails import validate_email
from modules.profile import Profile
from modules.skill_extractor import display_name, extract_skills


@dataclass
class ApplicationKit:
    linkedin_note: str
    linkedin_message: str
    form_answers: dict[str, str]
    ats: dict[str, list[str]]
    checklist: list[str]
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _trim_limit(parts: list[str], limit: int) -> str:
    text = " ".join(p for p in parts if p).strip()
    if len(text) <= limit:
        return text
    while len(parts) > 1 and len(" ".join(p for p in parts if p).strip()) > limit:
        parts = parts[:-1]
        text = " ".join(p for p in parts if p).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_kit(
    profile: Profile,
    opp: dict,
    resume_text: Optional[str] = None,
    ai=None,
) -> ApplicationKit:
    role = (opp.get("title") or "a vaga").strip()
    company = (opp.get("company") or "empresa").strip()
    area = opp.get("area") or "A"
    lang = "en" if opp.get("language") == "en" else "pt"

    raw_matched = opp.get("matched_json")
    matched = json.loads(raw_matched) if isinstance(raw_matched, str) and raw_matched else (raw_matched or [])
    matched_names = [display_name(m["skill"]) for m in matched if profile.can_claim(m["skill"])]

    raw_req = opp.get("requirements_json")
    req_skills = set(json.loads(raw_req) if isinstance(raw_req, str) and raw_req else (raw_req or []))
    if resume_text:
        cv_skills = extract_skills(resume_text)
    else:
        cv_skills = profile.claimable_skills()

    in_job_and_cv = sorted(display_name(s) for s in req_skills if s in cv_skills)
    in_profile_not_cv = sorted(display_name(s) for s in req_skills if s not in cv_skills and profile.can_claim(s))
    gaps = sorted(display_name(s) for s in req_skills if not profile.can_claim(s))

    evidence = resolve_evidence(profile, area, lang, opp)
    short_edu = (profile.education.get("short") or profile.education.get("degree") or "Tecnologia").strip()
    top_skills_txt = ", ".join(matched_names[:4]) or "Python e resolução de problemas"

    note = _trim_limit(
        [
            f"Olá! Vi a vaga de {role} na {company} e me identifiquei com os requisitos.",
            f"Sou estudante de {short_edu} com foco em {top_skills_txt}.",
            "Posso compartilhar meu currículo e projetos?",
        ],
        300,
    )
    message = _trim_limit(
        [
            f"Olá! Tenho interesse na oportunidade de {role} na {company}.",
            f"Sou estudante de {short_edu} e venho trabalhando com {top_skills_txt}.",
            evidence,
            "Caso faça sentido, fico à disposição para conversar sobre o processo seletivo.",
        ],
        800,
    )

    form_answers = {
        "Por que você tem interesse nesta vaga?": (
            f"A vaga de {role} na {company} está alinhada à minha formação em {short_edu} "
            f"e às competências que venho praticando ({top_skills_txt})."
        ),
        "Fale sobre um projeto relevante": evidence,
        "Quais suas principais competências para a vaga?": (
            f"Entre os requisitos da vaga, tenho base comprovada em {', '.join(matched_names)}."
            if matched_names
            else f"Tenho base acadêmica e prática em {top_skills_txt} e disposição para aprender rápido."
        ),
    }

    checklist = [
        f"Abrir o formulário oficial de {role} em {company}",
        "Confirmar se as competências que você domina aparecem no currículo enviado",
    ]
    if in_profile_not_cv:
        checklist.append("Considerar destacar no PDF (já confirmadas no perfil): " + ", ".join(in_profile_not_cv))
    if gaps:
        checklist.append("Competências ausentes (NÃO incluir se não dominar): " + ", ".join(gaps))
    checklist.append("Marcar como 'Candidatura via portal' no dashboard após enviar")

    all_errors: list[str] = []
    all_warnings: list[str] = []
    ignore = [role, company]
    for label, txt in [("linkedin_note", note), ("linkedin_message", message), *form_answers.items()]:
        rep = validate_email("", txt, profile, kind="kit", ignore_terms=ignore)
        for e in rep.errors:
            all_errors.append(f"[{label}] {e}")
        for w in rep.warnings:
            all_warnings.append(f"[{label}] {w}")

    return ApplicationKit(
        linkedin_note=note,
        linkedin_message=message,
        form_answers=form_answers,
        ats={
            "na_vaga_e_no_curriculo": in_job_and_cv,
            "no_perfil_mas_fora_do_curriculo": in_profile_not_cv,
            "lacunas": gaps,
        },
        checklist=checklist,
        errors=all_errors,
        warnings=all_warnings,
    )
