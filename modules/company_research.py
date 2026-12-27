"""Pesquisa institucional LEGÍTIMA: apenas páginas oficiais, respeitando robots.txt.

Não faz scraping de redes sociais nem de buscadores. O fluxo é:
  1) você (ou o Claude no chat) informa o site/página de carreiras da empresa;
  2) o sistema abre ESSA página (e poucas páginas ligadas a ela no mesmo domínio),
     com pausa entre requisições, e procura links de carreiras e e-mails publicados.
"""
from __future__ import annotations

import re
import time
from html.parser import HTMLParser
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from database.db import Database, now_iso
from modules.job_search import normalize_company

CAREER_HINTS = re.compile(r"carreira|career|trabalhe|vagas|jobs|talent|oportunidades|join-us|work-with", re.I)


class RobotsDisallowed(Exception):
    pass


class PoliteFetcher:
    """Busca páginas respeitando robots.txt e com intervalo mínimo entre requisições.

    `get_text(url)` deve devolver o texto, `None` para 404 e levantar erro nos demais casos.
    Se o robots.txt não puder ser lido (erro diferente de 404), a busca é NEGADA por precaução.
    """

    def __init__(self, user_agent: str, get_text: Callable[[str], Optional[str]], delay: float = 1.0,
                 sleep=time.sleep):
        self.user_agent, self.get_text, self.delay, self._sleep = user_agent, get_text, delay, sleep
        self._robots: dict[str, Optional[RobotFileParser]] = {}
        self._fetched = 0

    def allowed(self, url: str) -> bool:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self._robots:
            try:
                txt = self.get_text(f"{origin}/robots.txt")
            except Exception:
                self._robots[origin] = None
                return False
            rp = RobotFileParser()
            rp.parse((txt or "").splitlines())
            self._robots[origin] = rp
        cached_rp = self._robots[origin]
        return bool(cached_rp and cached_rp.can_fetch(self.user_agent, url))

    def get_optional(self, url: str) -> Optional[str]:
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        if self._fetched:
            self._sleep(self.delay)
        self._fetched += 1
        return self.get_text(url)

    def get(self, url: str) -> str:
        return self.get_optional(url) or ""


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href, self._text = None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._text).strip()))
            self._href = None


def domain_of(url: str) -> str:
    host = urlparse(url if "//" in url else f"https://{url}").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def upsert_company(db: Database, name: str, website: str = "", careers_url: str = "", notes: str = "") -> int:
    key = normalize_company(name)
    row = db.one("SELECT id FROM companies WHERE company_key = ?", [key])
    data = {"name": name, "website": website or None, "careers_url": careers_url or None,
            "domain": domain_of(website or careers_url) or None, "notes": notes or None}
    if row:
        db.update("companies", row["id"], {k: v for k, v in data.items() if v})
        return row["id"]
    return db.insert("companies", {"company_key": key, "created_at": now_iso(), **data})


def discover_careers_links(fetcher: PoliteFetcher, website: str) -> list[str]:
    """Abre UMA página (a home informada) e lista links que parecem ser de carreiras."""
    html = fetcher.get(website)
    parser = _Links()
    parser.feed(html)
    out = []
    for href, text in parser.links:
        if href and not href.startswith(("mailto:", "javascript:", "#")) and (CAREER_HINTS.search(href) or CAREER_HINTS.search(text)):
            full = urljoin(website, href)
            if full not in out:
                out.append(full)
    return out[:10]


def suggested_queries(company: str, area_label: str = "tecnologia") -> list[str]:
    """Consultas para pesquisa MANUAL (ou para pedir ao Claude no chat, com busca na web)."""
    return [
        f'"{company}" carreiras estágio {area_label}',
        f'"{company}" talent acquisition recrutamento tecnologia',
        f'"{company}" trabalhe conosco',
        f'site:linkedin.com/company "{company}" (consulta manual; não automatizar)',
    ]
