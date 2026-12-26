"""Barreiras contra afirmações não comprovadas em e-mails (valem para modelos E para texto de IA)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from modules.profile import Profile
from modules.skill_extractor import display_name, extract_skills

FIRST_CONTACT = ("vaga", "espontanea", "encaminhamento")
_CLOSING = re.compile(r"\n(?:Atenciosamente|Best regards|Kind regards|Sincerely)[,.]", re.I)
_PLACEHOLDER = re.compile(r"\[[^\]\n]*\]|\{[^}\n]*\}|PREENCHER|TODO|lorem ipsum", re.I)
_ATTACH = re.compile(r"\banexo\b|em anexo|\battached\b|\battachment\b|\benclosed\b", re.I)
_SENIOR_CLAIMS = re.compile(r"\b(especialista|expert|senior|sênior|sr\.)\b", re.I)
_YEARS = re.compile(r"\b\d+\s*\+?\s*(anos|years)\b", re.I)
_QUANT = re.compile(r"\d+\s*%|\b\d+\s*x\b|\breduzi|\breduced\b|\beconomizei|\bsaved\b|\baumentei|\bincreased\b", re.I)
_URL_OR_MAIL = re.compile(r"https?://\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\b(?:www\.)\S+")


@dataclass
class GuardrailReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def count_words(body: str) -> int:
    """Conta palavras do corpo, sem a assinatura."""
    m = _CLOSING.search(body)
    core = body[: m.start()] if m else body
    return len(re.findall(r"\w+", core, flags=re.UNICODE))


def _allowed_identity_refs(profile: Profile) -> set[str]:
    idt = profile.identity
    out = set()
    for key in ("email", "linkedin_url", "github_url", "portfolio_url"):
        val = str(idt.get(key, "")).strip().rstrip("/").lower()
        if val:
            out.add(val)
    return out


def _check_external_links(text: str, profile: Profile) -> bool:
    allowed = _allowed_identity_refs(profile)
    for m in _URL_OR_MAIL.finditer(text):
        tok = m.group(0).strip().rstrip(".,;:!?)\"'").rstrip("/").lower()
        if not tok:
            continue
        if tok not in allowed:
            return True
    return False


def validate_email(subject: str, body: str, profile: Profile, *, kind: str = "vaga",
                   has_attachment: bool = False, ignore_terms: Iterable[str] = ()) -> GuardrailReport:
    rep = GuardrailReport()
    text = f"{subject}\n{body}"

    if _PLACEHOLDER.search(text):
        rep.errors.append("restam placeholders/campos não preenchidos no texto")

    if _check_external_links(text, profile):
        rep.errors.append("contém link/e-mail fora do perfil")

    scan = _URL_OR_MAIL.sub(" ", text)
    for term in ignore_terms:  # cargo/empresa podem citar tecnologias sem que isso seja uma afirmação minha
        if term:
            scan = re.sub(re.escape(term), " ", scan, flags=re.I)
    unsupported = sorted(s for s in extract_skills(scan) if not profile.can_claim(s))
    if unsupported:
        rep.errors.append("menciona competências não comprovadas no perfil: " + ", ".join(display_name(s) for s in unsupported))

    if not has_attachment and _ATTACH.search(text):
        rep.errors.append("afirma que há anexo, mas nenhum arquivo está anexado")
    if _SENIOR_CLAIMS.search(scan):
        rep.errors.append("usa termo de senioridade/expertise não compatível com o perfil")
    if _YEARS.search(scan):
        rep.errors.append("cita anos de experiência (não comprovado)")
    if _QUANT.search(scan):
        rep.errors.append("cita resultado quantitativo não comprovado")

    for rule in (profile.data.get("guardrails") or {}).get("forbidden_claims") or []:
        pat = rule.get("pattern") if isinstance(rule, dict) else None
        reason = rule.get("reason", "afirmação proibida pelo perfil") if isinstance(rule, dict) else ""
        if pat and re.search(pat, scan, flags=re.I):
            rep.errors.append(reason)

    if kind == "kit":
        return rep

    n = count_words(body)
    if kind in FIRST_CONTACT and kind != "encaminhamento":
        if n < 60 or n > 170:
            rep.errors.append(f"tamanho fora do aceitável ({n} palavras; ideal 80-150)")
        elif n < 80 or n > 150:
            rep.warnings.append(f"fora da faixa preferencial de 80-150 palavras ({n})")
    elif n > 150:
        rep.warnings.append(f"mensagem longa para o tipo '{kind}' ({n} palavras)")
    if len(subject) > 100:
        rep.warnings.append("assunto longo (>100 caracteres)")
    return rep
