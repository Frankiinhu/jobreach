"""Interface de linha de comando. Uso: python cli.py <comando> --help"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from bootstrap import build_context
from integrations.job_sources import build_sources, load_watchlist
from modules import followup_manager, reporting
from modules.demo import purge_demo, seed_demo
from modules.job_search import import_pasted, ingest, is_relevant_title, read_csv_jobs, rescore_all
from modules.logging_utils import get_logger
from modules.outreach import OutreachError
from modules.recruiter_finder import add_contact, contacts_from_job_posting, mark_do_not_contact
from modules.resume_analyzer import extract_pdf_text, format_report

log = get_logger("cli")


def cmd_init(ctx, a):
    print(f"Banco inicializado em {ctx.settings.db_path}")
    print(f"Modo de e-mail: {ctx.settings.gmail_mode} | limites: {ctx.settings.max_per_day}/dia, {ctx.settings.max_per_week}/semana")
    missing = ctx.profile.missing_identity_fields()
    if missing:
        print("PREENCHER em profile.yaml (identity):", ", ".join(missing))
    uncon = ctx.profile.unconfirmed_skills()
    if uncon:
        print("Competências NÃO confirmadas (ignoradas):", ", ".join(uncon))


def cmd_profile(ctx, a):
    text = extract_pdf_text(a.pdf) if a.pdf else None
    print(format_report(ctx.profile, text))


def cmd_import_jobs(ctx, a):
    rep = ingest(ctx.db, ctx.profile, read_csv_jobs(a.csv), source="csv")
    print(f"{rep.new} novas | {rep.duplicates} duplicadas")


def cmd_add_job(ctx, a):
    desc = Path(a.description_file).read_text(encoding="utf-8") if a.description_file else a.description or ""
    rep = import_pasted(ctx.db, ctx.profile, a.title, a.company, desc, a.url or "", a.location or "")
    print(f"{rep.new} nova(s) | {rep.duplicates} duplicada(s)")


def cmd_fetch_jobs(ctx, a):
    sources = build_sources(ctx.settings, load_watchlist(ctx.settings.watchlist_path), title_filter=is_relevant_title)
    if not sources:
        print("Nenhuma fonte configurada (watchlist.yaml / chaves no .env). Use import-jobs ou add-job.")
        return
    for src in sources:
        try:
            rep = ingest(ctx.db, ctx.profile, src.fetch(), source=src.name, only_relevant=True)
            print(f"[{src.name}] {rep.new} novas | {rep.duplicates} duplicadas | {rep.skipped_irrelevant} irrelevantes")
        except Exception as exc:  # uma fonte fora do ar não derruba as demais
            log.warning("fonte %s falhou: %s", src.name, type(exc).__name__)


def cmd_rescore(ctx, a):
    print(f"{rescore_all(ctx.db, ctx.profile)} vagas recalculadas")


def cmd_contacts_from_posting(ctx, a):
    print("contatos criados:", contacts_from_job_posting(ctx.db, a.opp) or "nenhum e-mail publicado na descrição")


def cmd_add_contact(ctx, a):
    cid, v = add_contact(ctx.db, a.company, name=a.name or "", role=a.role or "", email=a.email, source_type=a.source_type,
                         source_url=a.source_url or "", attested=a.attested, opportunity_id=a.opp,
                         source_text=None)
    print("criado:" if cid else "REJEITADO:", cid or "; ".join(v.errors), "|", "; ".join(v.warnings))


def cmd_prepare(ctx, a):
    eid = ctx.outreach.prepare_email(a.contact, a.opp, a.kind, a.lang)
    em = ctx.db.get("emails", eid)
    print(f"E-mail {eid} aguardando aprovação.\nAssunto: {em['subject']}\n\n{em['body']}")


def cmd_review(ctx, a):
    for em in ctx.db.query("SELECT e.id, e.kind, e.subject, e.status FROM emails e WHERE status IN ('aguardando_aprovacao','aprovado') ORDER BY id"):
        print(f"#{em['id']} [{em['status']}] ({em['kind']}) {em['subject']}")
    print("Cota restante:", ctx.outreach.remaining_quota())


def cmd_approve(ctx, a):
    ctx.outreach.approve(a.email_id)
    print(f"E-mail {a.email_id} aprovado. Envie com: python cli.py send {a.email_id}")


def cmd_send(ctx, a):
    print(ctx.outreach.send(a.email_id))


def cmd_replies(ctx, a):
    print(f"{ctx.outreach.sync_replies()} resposta(s) nova(s)")


def cmd_followups(ctx, a):
    due = followup_manager.due_followups(ctx.db, ctx.settings, date.today())
    for r in due:
        print(f"e-mail #{r['id']} para {r['contact_name'] or r['contact_company']} (vencia em {r['due_date']}) -> python cli.py followup {r['id']}")
    if not due:
        print("Nenhum follow-up pendente.")


def cmd_followup(ctx, a):
    eid = ctx.outreach.prepare_followup(a.email_id)
    print(f"Follow-up {eid} preparado e aguardando sua aprovação.")


def cmd_dnc(ctx, a):
    mark_do_not_contact(ctx.db, a.contact, a.reason or "solicitado")
    print("contato marcado como não contatar")


def cmd_daily(ctx, a):
    """Rotina agendável. NUNCA envia e-mails: só busca, pontua, sincroniza respostas e sugere ações."""
    cmd_fetch_jobs(ctx, a)
    created = 0
    for row in ctx.db.query("SELECT id FROM opportunities WHERE score >= 70 AND passes_filters = 1 AND crm_status = 'Oportunidade identificada'"):
        created += len(contacts_from_job_posting(ctx.db, row["id"]))
    print(f"contatos publicados nas vagas: {created}")
    try:
        print(f"respostas novas: {ctx.outreach.sync_replies()}")
    except Exception as exc:
        log.warning("não foi possível sincronizar respostas: %s", type(exc).__name__)
    print("CRM:", followup_manager.refresh_crm(ctx.db, ctx.settings, date.today()))
    cmd_followups(ctx, a)
    cmd_review(ctx, a)


def cmd_seed_demo(ctx, a):
    print(seed_demo(ctx))


def cmd_purge_demo(ctx, a):
    print(purge_demo(ctx))


def cmd_export(ctx, a):
    out = Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)
    for t in ("opportunities", "contacts", "emails"):
        print(t, ctx.db.export_csv(t, str(out / f"{t}.csv")), "linhas")


def cmd_status(ctx, a):
    for k, v in reporting.overview(ctx.db, ctx.settings).items():
        print(f"{k}: {v}")
    print("cota:", ctx.outreach.remaining_quota())


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cli.py", description="Automação de prospecção profissional")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    add("init", cmd_init, "inicializa banco e confere o perfil")
    add("profile", cmd_profile, "matriz de cargos e conferência do PDF").add_argument("--pdf")
    add("import-jobs", cmd_import_jobs, "importa vagas de um CSV").add_argument("csv")
    p = add("add-job", cmd_add_job, "cadastra uma vaga colando a descrição")
    p.add_argument("--title", required=True); p.add_argument("--company", required=True)
    p.add_argument("--url"); p.add_argument("--location"); p.add_argument("--description"); p.add_argument("--description-file")
    add("fetch-jobs", cmd_fetch_jobs, "busca nas fontes do watchlist.yaml")
    add("rescore", cmd_rescore, "recalcula pontuações")
    add("contacts-from-posting", cmd_contacts_from_posting, "extrai e-mails publicados na descrição da vaga").add_argument("--opp", type=int, required=True)
    p = add("add-contact", cmd_add_contact, "cadastra contato (e-mail exige fonte)")
    p.add_argument("--company", required=True); p.add_argument("--name"); p.add_argument("--role"); p.add_argument("--email")
    p.add_argument("--source-type", default="manual_user_attested"); p.add_argument("--source-url")
    p.add_argument("--attested", action="store_true", help="declaro que este e-mail está publicado na URL informada")
    p.add_argument("--opp", type=int)
    p = add("prepare", cmd_prepare, "gera e-mail + rascunho (aguarda aprovação)")
    p.add_argument("--contact", type=int, required=True); p.add_argument("--opp", type=int)
    p.add_argument("--kind", default="vaga", choices=["vaga", "espontanea", "encaminhamento"]); p.add_argument("--lang", choices=["pt", "en"])
    add("review", cmd_review, "lista e-mails pendentes")
    add("approve", cmd_approve, "aprova um e-mail").add_argument("email_id", type=int)
    add("send", cmd_send, "envia e-mail APROVADO").add_argument("email_id", type=int)
    add("replies", cmd_replies, "verifica respostas")
    add("followups", cmd_followups, "lista follow-ups elegíveis")
    add("followup", cmd_followup, "prepara o follow-up de um e-mail enviado").add_argument("email_id", type=int)
    p = add("do-not-contact", cmd_dnc, "marca contato como não contatar")
    p.add_argument("contact", type=int); p.add_argument("--reason")
    add("daily", cmd_daily, "rotina diária (nunca envia)")
    add("seed-demo", cmd_seed_demo, "carrega dados fictícios (simulação)")
    add("purge-demo", cmd_purge_demo, "remove dados fictícios")
    add("export", cmd_export, "exporta CSVs").add_argument("--dir", default="data/export")
    add("status", cmd_status, "indicadores")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    ctx = build_context()
    try:
        args.fn(ctx, args)
    except OutreachError as exc:
        print(f"BLOQUEADO: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
