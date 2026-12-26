"""Importação de vaga a partir de URL (JSON-LD schema.org/JobPosting + fallback OpenGraph)."""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from typing import Any

from database.db import Database
from integrations.job_sources.base import html_to_text
from modules.company_research import PoliteFetcher, RobotsDisallowed
from modules.job_search import IngestReport, ingest
from modules.profile import Profile

_LD_JSON_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)


class _MetaAndTextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta: dict[str, str] = {}
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._in_title = False
        self._skip = False

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        d = {k.lower(): (v or "") for k, v in attrs}
        if t == "meta":
            key = (d.get("property") or d.get("name") or "").lower()
            if key and d.get("content"):
                self.meta[key] = d["content"].strip()
        elif t == "title":
            self._in_title = True
        elif t in ("script", "style", "noscript"):
            self._skip = True

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "title":
            self._in_title = False
        elif t in ("script", "style", "noscript"):
            self._skip = False

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        if not self._skip:
            txt = data.strip()
            if txt:
                self.text_parts.append(txt)


def _find_job_posting(obj: Any) -> dict | None:
    if isinstance(obj, dict):
        t = obj.get("@type")
        if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
            return obj
        if "@graph" in obj:
            found = _find_job_posting(obj["@graph"])
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_job_posting(item)
            if found:
                return found
    return None


def _extract_location(job_loc: Any) -> str:
    if isinstance(job_loc, list) and job_loc:
        job_loc = job_loc[0]
    if isinstance(job_loc, dict):
        addr = job_loc.get("address")
        if isinstance(addr, dict):
            parts = [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")]
            return ", ".join(str(p).strip() for p in parts if p and str(p).strip())
        if isinstance(addr, str):
            return addr.strip()
    return ""


def parse_job_page(html: str, url: str) -> dict:
    """Extrai metadados estruturados (JobPosting JSON-LD) ou faz fallback para OpenGraph/HTML."""
    raw = html or ""
    for m in _LD_JSON_RE.finditer(raw):
        try:
            data = json.loads(m.group(1).strip())
        except (ValueError, TypeError):
            continue
        jp = _find_job_posting(data)
        if jp:
            org = jp.get("hiringOrganization") or {}
            company = org.get("name", "") if isinstance(org, dict) else str(org)
            modality = "remota" if str(jp.get("jobLocationType") or "").upper() == "TELECOMMUTE" else ""
            valid = str(jp.get("validThrough") or "").strip()
            status = f"ativa (válida até {valid})" if valid else "importada via URL"
            return {
                "title": html_to_text(str(jp.get("title") or "")),
                "company": html_to_text(company),
                "location": _extract_location(jp.get("jobLocation")),
                "description": html_to_text(str(jp.get("description") or "")),
                "url": url,
                "modality": modality,
                "posting_status": status,
            }

    p = _MetaAndTextParser()
    p.feed(raw)
    title = p.meta.get("og:title") or " ".join(p.title_parts).strip()
    company = p.meta.get("og:site_name") or ""
    desc = p.meta.get("og:description") or "\n".join(p.text_parts)
    if len(desc) < 120 and p.text_parts:
        desc = "\n".join(p.text_parts)
    return {
        "title": title,
        "company": company,
        "location": "",
        "description": desc[:20000],
        "url": url,
        "modality": "",
        "posting_status": "importada via URL (sem JSON-LD)",
    }


def import_from_url(db: Database, profile: Profile, fetcher: PoliteFetcher, url: str) -> tuple[IngestReport, dict]:
    """Busca uma página respeitando robots.txt e ingere a vaga com source='url'."""
    try:
        html = fetcher.get_optional(url) if hasattr(fetcher, "get_optional") else fetcher.get(url)
    except RobotsDisallowed as exc:
        raise RobotsDisallowed(f"O robots.txt do site não permite leitura automática de {url}. Cole a descrição manualmente.") from exc
    if not html:
        raise ValueError(f"Não foi possível obter conteúdo da URL: {url}")
    parsed = parse_job_page(html, url)
    rep = ingest(db, profile, [parsed], source="url")
    return rep, parsed
