"""Execução compartilhada de busca de vagas e rotina diária (CLI e Dashboard)."""
from __future__ import annotations

from datetime import date

from bootstrap import build_fetcher
from integrations.job_sources import build_sources, load_watchlist
from modules import followup_manager
from modules.job_search import ingest, is_relevant_title
from modules.logging_utils import get_logger
from modules.posting_checker import check_postings
from modules.recruiter_finder import contacts_from_job_posting

log = get_logger("jobs_runner")


def fetch_all(ctx) -> list[str]:
    """Busca vagas em todas as fontes configuradas no watchlist e retorna linhas de relatório."""
    sources = build_sources(
        ctx.settings,
        load_watchlist(ctx.settings.watchlist_path),
        title_filter=is_relevant_title,
    )
    if not sources:
        return ["Nenhuma fonte configurada (watchlist.yaml / chaves no .env). Use import-jobs ou add-job."]
    lines: list[str] = []
    for src in sources:
        try:
            rep = ingest(ctx.db, ctx.profile, src.fetch(), source=src.name, only_relevant=True)
            lines.append(
                f"[{src.name}] {rep.new} novas | {rep.duplicates} duplicadas | {rep.skipped_irrelevant} irrelevantes"
            )
        except Exception as exc:  # uma fonte fora do ar não derruba as demais
            log.warning("fonte %s falhou: %s", src.name, type(exc).__name__)
            lines.append(f"[{src.name}] falha: {type(exc).__name__}")
    return lines


def run_daily(ctx, check_urls: bool = True) -> list[str]:
    """Rotina agendável. NUNCA envia e-mails: busca, pontua, verifica URLs/respostas e sugere ações."""
    lines = list(fetch_all(ctx))
    created = 0
    for row in ctx.db.query(
        "SELECT id FROM opportunities WHERE score >= 70 AND passes_filters = 1 "
        "AND crm_status = 'Oportunidade identificada'"
    ):
        created += len(contacts_from_job_posting(ctx.db, row["id"]))
    lines.append(f"contatos publicados nas vagas: {created}")

    if check_urls and not getattr(ctx.settings, "demo_mode", False):
        try:
            stats = check_postings(ctx.db, build_fetcher(ctx.settings), limit=15, include_demo=False)
            lines.append(f"checagem de vagas abertas: {stats}")
        except Exception as exc:
            log.warning("não foi possível verificar vagas abertas: %s", type(exc).__name__)
            lines.append(f"checagem de vagas abertas falhou: {type(exc).__name__}")

    try:
        lines.append(f"respostas novas: {ctx.outreach.sync_replies()}")
    except Exception as exc:
        log.warning("não foi possível sincronizar respostas: %s", type(exc).__name__)
        lines.append(f"não foi possível sincronizar respostas: {type(exc).__name__}")

    crm = followup_manager.refresh_crm(ctx.db, ctx.settings, date.today())
    lines.append(f"CRM: {crm}")

    due = followup_manager.due_followups(ctx.db, ctx.settings, date.today())
    if due:
        for r in due:
            lines.append(
                f"e-mail #{r['id']} para {r['contact_name'] or r['contact_company']} "
                f"(vencia em {r['due_date']}) -> python cli.py followup {r['id']}"
            )
    else:
        lines.append("Nenhum follow-up pendente.")

    pending = ctx.db.query(
        "SELECT e.id, e.kind, e.subject, e.status FROM emails e "
        "WHERE status IN ('aguardando_aprovacao','aprovado') ORDER BY id"
    )
    for em in pending:
        lines.append(f"#{em['id']} [{em['status']}] ({em['kind']}) {em['subject']}")
    lines.append(f"Cota restante: {ctx.outreach.remaining_quota()}")
    return lines
