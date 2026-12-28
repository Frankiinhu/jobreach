"""Geração de e-mails personalizados (PT/EN) a partir do perfil + vaga + contato.

Todos os textos pessoais vêm do profile.yaml (sem dados hardcoded no código).
Parte determinística + refinamento OPCIONAL por IA, aceito só se passar nos guardrails.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from database.models import EMAIL_KINDS
from modules.guardrails import count_words, validate_email
from modules.profile import LEVEL_LABEL, Profile
from modules.skill_extractor import display_name
from modules.utils import parse_json_field

MONTHS = {
    "pt": ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"],
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
}
AREA_PHRASE = {
    "pt": {"A": "análise e engenharia de dados", "B": "desenvolvimento de software", "C": "qualidade de software (QA)", "D": "ciência de dados e IA", "X": "tecnologia"},
    "en": {"A": "data analysis and data engineering", "B": "software development", "C": "software quality (QA)", "D": "data science and AI", "X": "technology"},
}
_GENERIC_NAME = re.compile(r"equipe|time|team|\brh\b|recrut|talent|careers|carreiras|recruiting|human resources|gente", re.I)
_SKIP_IN_STACK = {"automacao", "integracao de sistemas", "analise de dados", "mobile", "javascript", "bancos de dados",
                  "metodologias ageis", "algoritmos e estruturas de dados", "orientacao a objetos", "visualizacao de dados"}
_AREA_FALLBACK = {
    "A": (["sql", "plotly"], []), "B": (["apis rest", "sql"], []), "C": (["git"], []),
    "D": (["sql"], ["numpy"]), "X": (["sql", "apis rest"], []),
}
_EXCLUDE_BY_AREA = {
    "A": {"python", "pandas", "pdfplumber"},
    "B": {"python", "pandas", "pdfplumber", "react native", "typescript", "fastapi", "expo"},
    "C": {"python", "pandas", "pdfplumber", "apis rest"},
    "D": {"python", "pandas", "pdfplumber", "scikit-learn", "plotly", "machine learning"},
    "X": {"python", "pandas", "pdfplumber"},
}


@dataclass
class EmailDraft:
    subject: str
    body: str
    language: str
    kind: str
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    ai_used: bool = False

    @property
    def words(self) -> int:
        return count_words(self.body)


def _join(items: list[str], lang: str) -> str:
    items = [display_name(i) for i in items]
    if len(items) <= 1:
        return "".join(items)
    word = "e" if lang == "pt" else "and"
    return f"{', '.join(items[:-1])} {word} {items[-1]}"


def _first_name(name: Optional[str]) -> Optional[str]:
    if not name or _GENERIC_NAME.search(name):
        return None
    return name.strip().split()[0].title()


def _graduation(profile: Profile, lang: str) -> str:
    edu = profile.education
    if not (profile.email_settings.get("include_graduation", True) and edu.get("include_graduation_in_email", True)):
        return ""
    ym = edu.get("expected_completion", "")
    m = re.fullmatch(r"(\d{4})-(\d{2})", ym or "")
    if not m:
        return ""
    month = MONTHS[lang][int(m.group(2)) - 1]
    return f", com previsão de conclusão em {month} de {m.group(1)}" if lang == "pt" else f", expected to graduate in {month} {m.group(1)}"


def _signature(profile: Profile, lang: str) -> str:
    idt = profile.identity
    lines = ["Atenciosamente," if lang == "pt" else "Best regards,", idt.get("full_name", "")]
    lines.extend(
        idt[key].strip()
        for key in ("linkedin_url", "github_url", "portfolio_url", "email")
        if str(idt.get(key, "")).strip()
    )
    if profile.email_settings.get("include_phone") and idt.get("phone"):
        lines.append(idt["phone"])
    return "\n".join(lines)


def _pitch(profile: Profile, lang: str, key: str) -> str:
    block = (profile.data.get("pitch") or {}).get(lang) or {}
    val = block.get(key)
    return str(val).strip() if val else ""


def resolve_degree_phrase(profile: Profile, lang: str) -> str:
    custom = _pitch(profile, lang, "degree_phrase")
    if custom:
        return custom
    edu = profile.education
    degree = (edu.get("degree") or "").strip()
    inst = (edu.get("institution") or "").strip()
    if lang == "pt":
        if degree and inst:
            return f"estudante de {degree} na {inst}"
        return f"estudante de {degree}" if degree else (f"estudante na {inst}" if inst else "estudante de tecnologia")
    if degree and inst:
        return f"a {degree} student at {inst}"
    return f"a {degree} student" if degree else (f"a student at {inst}" if inst else "a technology student")


def resolve_languages_sentence(profile: Profile, lang: str) -> str:
    custom = _pitch(profile, lang, "languages_sentence")
    if custom:
        return custom
    langs = profile.data.get("languages") or []
    parts = []
    for item in langs:
        if not isinstance(item, dict):
            continue
        cert = str(item.get("certification") or "").strip()
        lname = str(item.get("name") or "").strip()
        lvl = str(item.get("level") or "").strip()
        if cert:
            parts.append(f"{cert} ({lname})" if lname else cert)
        elif lname and lvl:
            parts.append(f"{lname} ({lvl})")
    if not parts:
        return ""
    joined = ", ".join(parts)
    return f"Possuo certificação/nível em idiomas: {joined}." if lang == "pt" else f"Languages: {joined}."


def resolve_short_intro(profile: Profile, lang: str) -> str:
    custom = _pitch(profile, lang, "short_intro")
    if custom:
        return custom
    edu = profile.education
    short = (edu.get("short") or edu.get("degree") or "").strip()
    prof_skills = [n for n, s in profile.skills.items() if s.confirmed and s.level == "pratica_profissional"][:3]
    skills_str = _join(prof_skills, lang)
    if lang == "pt":
        base = f"Sou estudante de {short}" if short else "Sou estudante de tecnologia"
        return f"{base}, com experiência prática em {skills_str}." if skills_str else f"{base}."
    base = f"I'm a {short} student" if short else "I'm a technology student"
    return f"{base} with hands-on experience in {skills_str}." if skills_str else f"{base}."


def resolve_evidence(profile: Profile, area: str, lang: str, opp: Optional[dict] = None) -> str:
    ev = profile.data.get("evidence") or {}
    area_block = ev.get(area)
    if isinstance(area_block, dict) and str(area_block.get(lang) or "").strip():
        return str(area_block[lang]).strip()
    if opp:
        hp = parse_json_field(opp.get("highlight_projects_json"))
        for pid in hp:
            proj = profile.project(pid)
            if proj and isinstance(proj.get("pitch"), dict) and str(proj["pitch"].get(lang) or "").strip():
                return str(proj["pitch"][lang]).strip()
    default_block = ev.get("default")
    if isinstance(default_block, dict) and str(default_block.get(lang) or "").strip():
        return str(default_block[lang]).strip()
    raise ValueError("configure evidence no profile.yaml")


def _stack_sentence(profile: Profile, matched: list[dict], area: str, lang: str) -> str:
    exclude = _EXCLUDE_BY_AREA.get(area, _EXCLUDE_BY_AREA["X"])
    proj, fam = [], []
    for m in matched:
        s = m["skill"]
        if s in exclude or s in _SKIP_IN_STACK or not profile.can_claim(s):
            continue
        lvl = profile.level_of(s)
        if lvl == "pratica_projeto":
            proj.append(s)
        elif lvl in ("familiaridade", "academico"):
            fam.append(s)
    if not proj and not fam:
        fb_proj, fb_fam = _AREA_FALLBACK.get(area, _AREA_FALLBACK["X"])
        proj = [s for s in fb_proj if profile.can_claim(s) and s not in exclude]
        fam = [s for s in fb_fam if profile.can_claim(s) and s not in exclude]
    proj, fam = proj[:4], fam[:3]
    if lang == "pt":
        if proj and fam:
            return f"Também usei {_join(proj, lang)} em projetos acadêmicos e pessoais e tenho conhecimentos em {_join(fam, lang)}."
        if proj:
            return f"Também usei {_join(proj, lang)} em projetos acadêmicos e pessoais."
        return f"Também tenho conhecimentos em {_join(fam, lang)}." if fam else ""
    if proj and fam:
        return f"I have also used {_join(proj, lang)} in academic and personal projects and have working knowledge of {_join(fam, lang)}."
    if proj:
        return f"I have also used {_join(proj, lang)} in academic and personal projects."
    return f"I also have working knowledge of {_join(fam, lang)}." if fam else ""


def build_facts(profile: Profile) -> dict:
    """Fatos permitidos (usados como único material pela IA)."""
    return {
        "nome": profile.full_name,
        "formacao": f"{profile.education.get('degree')} - {profile.education.get('institution')} ({profile.education.get('status', 'cursando')})",
        "competencias": {display_name(n): LEVEL_LABEL.get(profile.level_of(n) or "", "") for n in sorted(profile.claimable_skills())},
        "projetos": [{"nome": p["name"], "descricao": " ".join(p["description"].split())} for p in profile.projects],
        "idiomas": profile.data.get("languages", []),
    }


def generate_email(profile: Profile, contact: dict, opportunity: Optional[dict] = None, kind: str = "vaga",
                   language: Optional[str] = None, with_attachment: bool = False, ai=None,
                   parent_subject: str = "", area: Optional[str] = None) -> EmailDraft:
    if not profile.full_name or not profile.identity.get("email"):
        raise ValueError("Preencha identity.full_name e identity.email no profile.yaml")
    opp = opportunity or {}
    lang = language or opp.get("language") or "pt"
    lang = "en" if lang == "en" else "pt"
    area = area or opp.get("area") or "A"
    if area not in ("A", "B", "C", "D", "X"):
        area = "X"
    role = opp.get("title") or ""
    company = opp.get("company") or contact.get("company") or ""
    if kind not in EMAIL_KINDS:
        raise ValueError(f"tipo de e-mail desconhecido: {kind}")
    matched = parse_json_field(opp.get("matched_json"))
    seed = int(opp.get("id") or contact.get("id") or 0)
    name = profile.full_name
    first = _first_name(contact.get("name"))
    pt = lang == "pt"

    if first:
        greet = f"Olá, {first}." if pt else f"Hello {first},"
    else:
        greet = f"Olá, equipe de recrutamento da {company}." if pt else f"Hello {company} recruiting team,"

    degree_phrase = resolve_degree_phrase(profile, lang)
    grad = _graduation(profile, lang)
    intro = (f"Meu nome é {name} e sou {degree_phrase}{grad}." if pt else f"My name is {name} and I'm {degree_phrase}{grad}.")

    lang_sent = resolve_languages_sentence(profile, lang)
    attach = "Meu currículo segue em anexo." if pt else "My resume is attached."
    offer = "Posso enviar meu currículo e portfólio caso seja útil." if pt else "I can send my resume and portfolio if useful."
    resources = attach if with_attachment else offer
    thanks = "Agradeço a atenção!" if pt else "Thank you for your time."
    stack = _stack_sentence(profile, matched, area, lang)
    edu_short = (profile.education.get("short") or profile.education.get("degree") or "Tecnologia").strip()

    if kind == "vaga":
        evidence = resolve_evidence(profile, area, lang, opp)
        hooks = (
            [f"Identifiquei a oportunidade de {role} na {company} e vi boa aderência entre os requisitos da vaga e a minha formação.",
             f"Escrevo por causa da vaga de {role} na {company}, que combina bem com o que venho estudando e desenvolvendo."]
            if pt else
            [f"I came across the {role} opening at {company} and see a good match between its requirements and my background.",
             f"I'm writing about the {role} position at {company}, which fits well with what I've been studying and building."]
        )
        ask = ("Gostaria de saber se podemos conversar sobre a posição e o processo seletivo." if pt
               else "I'd welcome the chance to talk about the role and the selection process.")
        subject = f"Interesse na oportunidade de {role} — {name}" if pt else f"Interest in the {role} opportunity — {name}"
        parts = [greet, f"{intro} {hooks[seed % 2]}", evidence, stack, lang_sent, resources, ask, thanks]
        optional_drop = [5, 4, 3]
    elif kind == "espontanea":
        evidence = resolve_evidence(profile, area, lang, opp)
        hook = (f"Estou buscando uma oportunidade de estágio ou nível júnior em {AREA_PHRASE['pt'][area]} e gostaria de me apresentar à equipe da {company}."
                if pt else f"I'm looking for an internship or junior role in {AREA_PHRASE['en'][area]} and would like to introduce myself to the {company} team.")
        ask = ("Se houver ou surgir uma posição compatível, gostaria de conversar sobre o processo seletivo." if pt
               else "If a suitable position is open or opens up, I'd welcome the chance to talk about the selection process.")
        subject = (f"Apresentação — estudante de {edu_short} — {name}" if pt
                   else f"Introduction — {edu_short} student — {name}")
        parts = [greet, f"{intro} {hook}", evidence, stack, lang_sent, resources, ask, thanks]
        optional_drop = [5, 4, 3]
    elif kind == "encaminhamento":
        short_intro = resolve_short_intro(profile, lang)
        body_core = (f"Estou me candidatando à vaga de {role} na {company} e queria saber se você poderia encaminhar meu currículo à equipe responsável, caso seja possível. "
                     f"{short_intro} {resources} Agradeço desde já!"
                     if pt else
                     f"I'm applying for the {role} position at {company} and wondered whether you could forward my resume to the hiring team, if possible. "
                     f"{short_intro} {resources} Thank you in advance!")
        subject = f"Encaminhamento de currículo — {role} — {name}" if pt else f"Resume referral — {role} — {name}"
        parts, optional_drop = [greet, body_core], []
    elif kind == "followup":
        what = f"a oportunidade de {role} na {company}" if role else f"a possibilidade de uma oportunidade na {company}"
        body_core = (f"Escrevi há alguns dias sobre {what} e queria apenas reforçar meu interesse. Fico à disposição para enviar qualquer informação adicional. {thanks}"
                     if pt else
                     (f"I wrote a few days ago about the {role} opportunity at {company} and wanted to briefly reinforce my interest. " if role
                      else f"I wrote a few days ago about opportunities at {company} and wanted to briefly reinforce my interest. ")
                     + f"I'm happy to send any additional information. {thanks}")
        base_subject = parent_subject or (f"Interesse na oportunidade de {role} — {name}" if pt else f"Interest in the {role} opportunity — {name}")
        subject = base_subject if base_subject.lower().startswith("re:") else f"Re: {base_subject}"
        parts, optional_drop = [greet, body_core], []
    else:
        raise ValueError(f"tipo de e-mail desconhecido: {kind}")

    def assemble(ps: list[str]) -> str:
        return "\n\n".join(p for p in ps if p) + "\n\n" + _signature(profile, lang)

    body = assemble(parts)
    for idx in optional_drop:
        if count_words(body) <= 150:
            break
        parts[idx] = ""
        body = assemble(parts)

    draft = EmailDraft(subject=subject, body=body, language=lang, kind=kind)
    ignore = [role, company]
    rep = validate_email(draft.subject, draft.body, profile, kind=kind, has_attachment=with_attachment, ignore_terms=ignore)
    draft.errors, draft.warnings = rep.errors, rep.warnings

    if ai is not None and kind in ("vaga", "espontanea") and not rep.errors:
        try:
            refined = ai.refine_email(draft, build_facts(profile), opp, with_attachment=with_attachment)
        except Exception as exc:
            draft.warnings.append(f"IA indisponível ({type(exc).__name__}); usando modelo determinístico")
            refined = None
        if refined:
            r_subject, r_body = refined
            r_body = r_body.strip()
            if _signature(profile, lang).splitlines()[0] not in r_body:
                r_body = r_body.rstrip() + "\n\n" + _signature(profile, lang)
            r_rep = validate_email(r_subject, r_body, profile, kind=kind, has_attachment=with_attachment, ignore_terms=ignore)
            if r_rep.ok:
                draft.subject, draft.body, draft.ai_used = r_subject, r_body, True
                draft.warnings = r_rep.warnings
            else:
                draft.warnings.append("texto da IA reprovado nos guardrails (" + "; ".join(r_rep.errors) + "); mantido o modelo determinístico")
    return draft
