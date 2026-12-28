"""Normalização, deduplicação, pontuação e gravação de vagas (de qualquer fonte)."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from database.db import Database, now_iso
from modules.job_matcher import score_opportunity
from modules.profile import Profile
from modules.skill_extractor import classify_area, detect_seniority, normalize


def normalize_company(name: str) -> str:
    n = normalize(name)
    n = re.sub(r"\b(ltda|s\.?a\.?|inc|llc|corp|eireli|me)\b\.?", "", n)
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def canonical_url(url: Optional[str]) -> str:
    if not url:
        return ""
    p = urlparse(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "ref", "source", "gh_src"))]
    path = p.path.rstrip("/")
    return urlunparse((p.scheme.lower(), p.netloc.lower(), path, "", urlencode(q), ""))


def dedupe_key(company: str, title: str, location: str) -> str:
    base = "|".join([normalize_company(company), normalize(title).strip(), normalize(location).strip()])
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def is_relevant_title(title: str) -> bool:
    """Pré-filtro barato para fontes grandes: só áreas-alvo e sem senioridade acima do perfil."""
    if classify_area(title, "") == "X":
        return False
    return detect_seniority(title, "")[0] not in ("sênior", "pleno")


@dataclass
class IngestReport:
    new_ids: list[int] = field(default_factory=list)
    duplicates: int = 0
    skipped_irrelevant: int = 0

    @property
    def new(self) -> int:
        return len(self.new_ids)


def _record(raw: dict, profile: Profile, source: str, is_demo: bool) -> dict:
    title = (raw.get("title") or "").strip()
    company = (raw.get("company") or "").strip()
    location = (raw.get("location") or "").strip()
    desc = (raw.get("description") or "")[:20000]
    url = canonical_url(raw.get("url"))
    res = score_opportunity(
        {"title": title, "description": desc, "location": location, "modality": raw.get("modality")}, profile
    )
    return {
        "dedupe_key": dedupe_key(company, title, location),
        "url": url or None, "title": title, "company": company, "company_key": normalize_company(company),
        "location": location, "salary_text": raw.get("salary_text") or None, "description": desc,
        **res.db_fields(),
        "source": source, "found_at": now_iso(),
        "posting_status": raw.get("posting_status") or "não verificada",
        "is_demo": int(is_demo),
    }


def ingest(db: Database, profile: Profile, raw_jobs: Iterable[dict], source: str,
           only_relevant: bool = False, is_demo: bool = False) -> IngestReport:
    rep = IngestReport()
    for raw in raw_jobs:
        if not (raw.get("title") and raw.get("company")):
            continue
        if only_relevant and not is_relevant_title(raw["title"]):
            rep.skipped_irrelevant += 1
            continue
        rec = _record(raw, profile, source, is_demo)
        dup = db.one("SELECT id FROM opportunities WHERE dedupe_key = ?", [rec["dedupe_key"]])
        if not dup and rec["url"]:
            dup = db.one("SELECT id FROM opportunities WHERE url = ?", [rec["url"]])
        if dup:
            rep.duplicates += 1
            continue
        oid = db.insert("opportunities", rec)
        db.event("opportunity", oid, "identificada", f"{source}: {rec['title']} @ {rec['company']}")
        rep.new_ids.append(oid)
    return rep


def rescore_all(db: Database, profile: Profile) -> int:
    """Recalcula pontuações (use após editar o profile.yaml)."""
    rows = db.query("SELECT id, title, description, location, modality FROM opportunities")
    for r in rows:
        db.update("opportunities", r["id"], score_opportunity(r, profile).db_fields())
    return len(rows)


# ---------------------------------------------------------------- importação manual
_COLS = {
    "title": ["title", "cargo", "vaga", "titulo"], "company": ["company", "empresa"],
    "location": ["location", "local", "localizacao", "cidade"], "url": ["url", "link"],
    "description": ["description", "descricao", "requisitos"], "salary_text": ["salary", "salario", "bolsa"],
    "modality": ["modality", "modalidade"],
}


def read_csv_text(text: str) -> list[dict]:
    cleaned = text.lstrip("\ufeff")
    first_line = next((ln for ln in cleaned.splitlines() if ln.strip()), "")
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    out = []
    for row in csv.DictReader(io.StringIO(cleaned), delimiter=delimiter):
        low = {normalize(k).strip(): (v or "").strip() for k, v in row.items() if k}
        rec = {}
        for field_, aliases in _COLS.items():
            rec[field_] = next((low[a] for a in aliases if low.get(a)), "")
        out.append(rec)
    return out


def decode_csv_bytes(raw: bytes) -> str:
    """Decodifica CSVs em UTF-8 (com ou sem BOM) ou fallback cp1252/latin-1 (Excel Windows)."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_csv_jobs(path: str | Path) -> list[dict]:
    return read_csv_text(decode_csv_bytes(Path(path).read_bytes()))


def import_pasted(db: Database, profile: Profile, title: str, company: str, description: str,
                  url: str = "", location: str = "") -> IngestReport:
    return ingest(db, profile, [{"title": title, "company": company, "description": description,
                                 "url": url, "location": location}], source="manual")
