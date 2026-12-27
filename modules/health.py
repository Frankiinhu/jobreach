"""Diagnóstico de saúde da configuração, credenciais, anexos, fontes, IA e banco."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from integrations.job_sources import build_sources, load_watchlist


@dataclass
class Check:
    name: str
    level: str  # "ok" | "warn" | "error"
    detail: str


def run_checks(ctx, call_ai: bool = False) -> list[Check]:
    settings = ctx.settings
    profile = ctx.profile
    checks: list[Check] = []

    # 1. Modo Gmail
    mode_detail = f"GMAIL_MODE={settings.gmail_mode}"
    if getattr(settings, "demo_mode", False):
        mode_detail += " (DEMO_MODE ativo — dados em memória)"
    checks.append(Check("Modo Gmail", "ok", mode_detail))

    # 2. Perfil
    idt = profile.identity
    req_missing = [f for f in ("full_name", "email") if not str(idt.get(f, "")).strip()]
    opt_missing = [f for f in ("linkedin_url", "github_url") if not str(idt.get(f, "")).strip()]
    unconfirmed = profile.unconfirmed_skills()
    if req_missing:
        checks.append(Check("Perfil", "error", "campos obrigatórios ausentes: " + ", ".join(req_missing)))
    elif getattr(ctx, "profile_is_example", False):
        checks.append(Check("Perfil", "warn", "usando profile.example.yaml — crie seu profile.yaml para uso real"))
    elif opt_missing or unconfirmed:
        notes = []
        if opt_missing:
            notes.append("ausentes: " + ", ".join(opt_missing))
        if unconfirmed:
            notes.append(f"{len(unconfirmed)} skill(s) não confirmada(s)")
        checks.append(Check("Perfil", "warn", "; ".join(notes)))
    else:
        checks.append(Check("Perfil", "ok", "completo e sem pendências"))

    # 3. Credenciais Gmail (apenas fora de simulation)
    if not settings.is_simulation:
        secret = Path(settings.client_secret_file)
        token = Path(settings.token_file)
        if not secret.exists():
            checks.append(Check("Credenciais Gmail", "error", f"client_secret não encontrado em {secret}"))
        elif not token.exists():
            checks.append(Check("Credenciais Gmail", "warn", "token.json ausente — rode `python cli.py init` para autenticar"))
        else:
            age_days = (time.time() - token.stat().st_mtime) / 86400.0
            if age_days > 6.0:
                checks.append(
                    Check(
                        "Credenciais Gmail",
                        "warn",
                        f"token.json com {age_days:.1f} dias — OAuth em modo Testing expira em 7 dias",
                    )
                )
            else:
                checks.append(Check("Credenciais Gmail", "ok", f"OAuth autenticado (token com {age_days:.1f} dias)"))

    # 4. Anexos de currículo
    configured: list[tuple[str, Path]] = []
    if settings.resume_attachment:
        configured.append(("padrão", Path(settings.resume_attachment)))
    for area, path in sorted((settings.resume_attachments or {}).items()):
        configured.append((f"área {area}", Path(path)))

    if not configured:
        checks.append(Check("Anexos de currículo", "warn", "nenhum PDF configurado; e-mails serão enviados sem anexo"))
    else:
        missing_files = [f"{lbl} ({p})" for lbl, p in configured if not p.exists()]
        if missing_files:
            checks.append(Check("Anexos de currículo", "error", "arquivo(s) não encontrado(s): " + ", ".join(missing_files)))
        else:
            checks.append(Check("Anexos de currículo", "ok", f"{len(configured)} currículo(s) encontrado(s)"))

    # 5. Provedor de IA
    if ctx.ai is None:
        checks.append(Check("Provedor de IA", "ok", "desativado — usando geração determinística"))
    else:
        model = getattr(ctx.ai, "model", "desconhecido")
        label = f"{settings.ai_provider} ({model})"
        if not call_ai:
            checks.append(Check("Provedor de IA", "ok", f"configurado: {label}"))
        else:
            try:
                ctx.ai.complete_json("Responda apenas JSON.", '{"ping": true}')
                checks.append(Check("Provedor de IA", "ok", f"conexão OK: {label}"))
            except Exception as exc:
                checks.append(Check("Provedor de IA", "error", f"falha ao chamar IA ({type(exc).__name__}): {exc}"))

    # 6. Re-ranking semântico
    sem_backend = getattr(settings, "semantic_backend", "none")
    sem_weight = getattr(settings, "semantic_weight", 0.20)
    if sem_backend == "none":
        checks.append(Check("Re-ranking semântico", "ok", "desativado (SEMANTIC_BACKEND=none)"))
    else:
        try:
            from modules.semantic_reranker import build_embedder

            emb = build_embedder(settings)
            if emb is not None:
                checks.append(Check("Re-ranking semântico", "ok", f"ativo: {emb.name} (peso {sem_weight})"))
        except ImportError:
            checks.append(
                Check(
                    "Re-ranking semântico",
                    "warn",
                    f"backend '{sem_backend}' sem dependência instalada — rode `pip install -r requirements-semantic.txt`",
                )
            )
        except Exception as exc:
            checks.append(Check("Re-ranking semântico", "error", f"configuração inválida ({type(exc).__name__}): {exc}"))

    # 7. Fontes de vagas
    sources = build_sources(settings, load_watchlist(settings.watchlist_path))
    if not sources:
        checks.append(Check("Fontes de vagas", "warn", "nenhuma fonte ativa no watchlist.yaml"))
    else:
        names = ", ".join(s.name for s in sources)
        checks.append(Check("Fontes de vagas", "ok", f"{len(sources)} fonte(s) ativa(s): {names}"))

    # 7. Banco de dados
    db_path = settings.db_path
    if db_path == ":memory:":
        checks.append(Check("Banco de dados", "ok", "em memória (:memory:)"))
    elif os.path.exists(db_path):
        size_kb = os.path.getsize(db_path) / 1024.0
        checks.append(Check("Banco de dados", "ok", f"{db_path} ({size_kb:.1f} KB)"))
    else:
        checks.append(Check("Banco de dados", "warn", f"arquivo ainda não criado: {db_path}"))

    return checks


def summary_badge(checks: list[Check]) -> str:
    errors = sum(1 for c in checks if c.level == "error")
    warns = sum(1 for c in checks if c.level == "warn")
    if errors:
        return f"❌ [ERRO] {errors} erro(s)" + (f", {warns} aviso(s)" if warns else "")
    if warns:
        return f"⚠️ [AVISO] {warns} aviso(s)"
    return "✅ [OK] Saúde: OK"
