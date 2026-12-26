"""Geração de e-mails personalizados (PT/EN) a partir do perfil + vaga + contato.

Parte determinística (modelos com fatos do perfil) + refinamento OPCIONAL por IA,
que só é aceito se passar nos guardrails; caso contrário, vale o texto determinístico.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from modules.guardrails import GuardrailReport, count_words, validate_email
from modules.profile import LEVEL_LABEL, Profile
from modules.skill_extractor import display_name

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

EVIDENCE = {
    "pt": {
        "A": "Em minha experiência como monitor e auxiliar administrativo em uma escola de idiomas, desenvolvi em Python uma automação que extraía dados de extratos bancários em PDF e os cruzava com cadastros usando Pandas, para apoiar a conferência mensal de pagamentos.",
        "B": "Em minha experiência como auxiliar administrativo, desenvolvi em Python uma automação que integrava dados de extratos em PDF a cadastros internos. No projeto NimbusVita, usei React Native, TypeScript e FastAPI.",
        "C": "Tenho base em lógica de programação, Python e APIs REST, além de experiência prática em rotinas de conferência de dados: desenvolvi uma automação em Python que cruzava informações de extratos em PDF com cadastros internos.",
        "D": "No projeto NimbusVita, treinei e avaliei modelos com Scikit-Learn e criei um dashboard com Dash e Plotly; no trabalho, usei Pandas em uma automação de tratamento de dados.",
    },
    "en": {
        "A": "As a monitor and administrative assistant at a language school, I built a Python automation that extracted data from PDF bank statements and cross-referenced it with student records using Pandas, to support the monthly payment check.",
        "B": "As an administrative assistant, I built a Python automation that integrated data from PDF statements with internal records. In my NimbusVita project, I used React Native, TypeScript and FastAPI.",
        "C": "I have a solid base in programming logic, Python and REST APIs, plus hands-on experience with data-checking routines: I built a Python automation that cross-referenced PDF statement data with internal records.",
        "D": "In my NimbusVita project, I trained and evaluated models with Scikit-Learn and built a Dash/Plotly dashboard; at work, I used Pandas in a data-processing automation.",
    },
}
EVIDENCE["pt"]["X"], EVIDENCE["en"]["X"] = EVIDENCE["pt"]["A"], EVIDENCE["en"]["A"]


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
    for key in ("linkedin_url", "github_url", "portfolio_url", "email"):
        if str(idt.get(key, "")).strip():
            lines.append(idt[key].strip())
    if profile.email_settings.get("include_phone") and idt.get("phone"):
        lines.append(idt["phone"])
    return "\n".join(lines)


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
        "formacao": f"{profile.education.get('degree')} - {profile.education.get('institution')} (cursando)",
        "competencias": {display_name(n): LEVEL_LABEL.get(profile.level_of(n), "") for n in sorted(profile.claimable_skills())},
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
    if area not in EVIDENCE[lang]:
        area = "X"
    role = opp.get("title") or ""
    company = opp.get("company") or contact.get("company") or ""
    matched = json.loads(opp["matched_json"]) if isinstance(opp.get("matched_json"), str) else (opp.get("matched_json") or [])
    seed = int(opp.get("id") or contact.get("id") or 0)
    name = profile.full_name
    first = _first_name(contact.get("name"))
    pt = lang == "pt"

    if first:
        greet = f"Olá, {first}." if pt else f"Hello {first},"
    else:
        greet = f"Olá, equipe de recrutamento da {company}." if pt else f"Hello {company} recruiting team,"

    degree_pt = "estudante de Bacharelado em Sistemas de Informação na Universidade Federal Rural de Pernambuco (UFRPE)"
    degree_en = "a Bachelor's student in Information Systems at the Federal Rural University of Pernambuco (UFRPE)"
    grad = _graduation(profile, lang)
    intro = (f"Meu nome é {name} e sou {degree_pt}{grad}." if pt else f"My name is {name} and I'm {degree_en}{grad}.")

    english = "Possuo certificação Cambridge C1 Advanced (CAE) em inglês." if pt else "I hold the Cambridge C1 Advanced (CAE) certificate in English."
    attach = "Meu currículo segue em anexo." if pt else "My resume is attached."
    offer = "Posso enviar meu currículo e portfólio caso seja útil." if pt else "I can send my resume and portfolio if useful."
    resources = attach if with_attachment else offer
    thanks = "Agradeço a atenção!" if pt else "Thank you for your time."
    stack = _stack_sentence(profile, matched, area, lang)
    evidence = EVIDENCE[lang][area]

    if kind == "vaga":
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
        parts = [greet, f"{intro} {hooks[seed % 2]}", evidence, stack, english, resources, ask, thanks]
        optional_drop = [5, 4, 3]  # ordem de corte se passar de 150 palavras
    elif kind == "espontanea":
        hook = (f"Estou buscando uma oportunidade de estágio ou nível júnior em {AREA_PHRASE['pt'][area]} e gostaria de me apresentar à equipe da {company}."
                if pt else f"I'm looking for an internship or junior role in {AREA_PHRASE['en'][area]} and would like to introduce myself to the {company} team.")
        ask = ("Se houver ou surgir uma posição compatível, gostaria de conversar sobre o processo seletivo." if pt
               else "If a suitable position is open or opens up, I'd welcome the chance to talk about the selection process.")
        subject = (f"Apresentação — estudante de Sistemas de Informação (UFRPE) — {name}" if pt
                   else f"Introduction — Information Systems student (UFRPE) — {name}")
        parts = [greet, f"{intro} {hook}", evidence, stack, english, resources, ask, thanks]
        optional_drop = [5, 4, 3]
    elif kind == "encaminhamento":
        body_core = (f"Estou me candidatando à vaga de {role} na {company} e queria saber se você poderia encaminhar meu currículo à equipe responsável, caso seja possível. "
                     f"Sou estudante de Sistemas de Informação na UFRPE, com experiência prática em Python e Pandas e em automação de processos administrativos. {resources} Agradeço desde já!"
                     if pt else
                     f"I'm applying for the {role} position at {company} and wondered whether you could forward my resume to the hiring team, if possible. "
                     f"I'm an Information Systems student at UFRPE with hands-on experience in Python, Pandas and administrative process automation. {resources} Thank you in advance!")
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
    for idx in optional_drop:  # corta frases opcionais até caber no limite preferencial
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
        except Exception as exc:  # falha de rede/cota nunca derruba o fluxo
            draft.warnings.append(f"IA indisponível ({type(exc).__name__}); usando modelo determinístico")
            refined = None
        if refined:
            r_subject, r_body = refined
            r_body = r_body.strip()
            if _signature(profile, lang).splitlines()[0] not in r_body:  # garante assinatura padrão
                r_body = r_body.rstrip() + "\n\n" + _signature(profile, lang)
            r_rep = validate_email(r_subject, r_body, profile, kind=kind, has_attachment=with_attachment, ignore_terms=ignore)
            if r_rep.ok:
                draft.subject, draft.body, draft.ai_used = r_subject, r_body, True
                draft.warnings = r_rep.warnings
            else:
                draft.warnings.append("texto da IA reprovado nos guardrails (" + "; ".join(r_rep.errors) + "); mantido o modelo determinístico")
    return draft
