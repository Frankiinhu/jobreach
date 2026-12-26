"""Logging com redação automática de segredos (tokens, chaves de API)."""
from __future__ import annotations

import logging
import re

_PATTERNS = [
    re.compile(r"ya29\.[\w\-\.]+"),
    re.compile(r"sk-ant-[\w\-]+"),
    re.compile(r"Bearer\s+[\w\-\.]+", re.I),
    re.compile(r"(client_secret|refresh_token|access_token|api_key|app_key|password)(['\"]?\s*[:=]\s*['\"]?)[^\s'\",}]+", re.I),
]


def redact(text: str) -> str:
    out = str(text)
    out = _PATTERNS[0].sub("[REDACTED]", out)
    out = _PATTERNS[1].sub("[REDACTED]", out)
    out = _PATTERNS[2].sub("Bearer [REDACTED]", out)
    out = _PATTERNS[3].sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", out)
    return out


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


def get_logger(name: str = "outreach") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handler.addFilter(RedactingFilter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger
