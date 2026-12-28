"""Cliente HTTP educado (User-Agent identificado, pausa entre chamadas) e utilidades de conectores."""
from __future__ import annotations

import html
import re
import time
from typing import Any, Callable, Optional

WORKPLACE_MAP: dict[str, str] = {
    "remote": "remota",
    "hybrid": "híbrida",
    "on-site": "presencial",
    "onsite": "presencial",
}


def normalize_workplace(raw: Any) -> str:
    """Normaliza valores de modalidade vindos de APIs ATS (Remote, Hybrid, on-site, OnSite)."""
    key = str(raw or "").strip().lower().replace(" ", "")
    return WORKPLACE_MAP.get(key, "")


class BoardJobSource:
    """Base compartilhada para conectores baseados em lista de boards/tokens."""

    def __init__(
        self,
        boards: list[dict[str, Any]],
        http: Any,
        title_filter: Optional[Callable[[str], bool]] = None,
    ):
        self.boards = boards
        self.http = http
        self.title_filter = title_filter or (lambda _t: True)


class HttpClient:
    def __init__(self, user_agent: str, delay: float = 1.0, timeout: int = 20, sleep=time.sleep):
        self.user_agent = user_agent
        self.delay = delay
        self.timeout = timeout
        self._sleep = sleep
        self.calls = 0

    def _get(self, url: str, params: Optional[dict] = None, headers: Optional[dict] = None):
        import requests

        if self.calls:
            self._sleep(self.delay)
        self.calls += 1
        req_headers = {"User-Agent": self.user_agent}
        if headers:
            req_headers.update(headers)
        return requests.get(url, params=params, timeout=self.timeout, headers=req_headers)

    def get_json(self, url: str, params: Optional[dict] = None, headers: Optional[dict] = None) -> Any:
        r = self._get(url, params, headers=headers)
        r.raise_for_status()
        return r.json()

    def get_text(self, url: str, params: Optional[dict] = None, headers: Optional[dict] = None) -> Optional[str]:
        """Retorna None em 404 (ex.: robots.txt inexistente); levanta erro nos demais casos."""
        r = self._get(url, params, headers=headers)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.text


def html_to_text(raw: str) -> str:
    text = html.unescape(html.unescape(raw or ""))
    text = re.sub(r"<(br|/p|/li|/h\d|/div)\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    lines = (re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines())
    return "\n".join(ln for ln in lines if ln)
