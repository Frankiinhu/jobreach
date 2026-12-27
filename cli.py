"""Interface de linha de comando. Uso: python cli.py <comando> --help"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from bootstrap import build_context, build_fetcher
from modules import followup_manager, reporting
from modules.demo import purge_demo, seed_demo
from modules.job_import import import_from_url
from modules.job_search import import_pasted, ingest, read_csv_jobs, rescore_all
from modules.logging_utils import get_logger
from modules.outreach import OutreachError
from modules.posting_checker import check_postings
from modules.profile import Profile
from modules.profile_builder import draft_profile_from_text, suggest_queries
from modules.recruiter_finder import add_contact, contacts_from_job_posting, mark_do_not_contact
from modules.resume_analyzer import extract_pdf_text, format_report, market_gaps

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


def cmd_onboard(ctx, a):
    import yaml

    text = extract_pdf_text(a.pdf)
    ai = ctx.ai if a.use_ai else None
    draft = draft_profile_from_text(text, ai=ai)
    out_path = Path(a.out)
    out_path.write_text(yaml.safe_dump(draft, allow_unicode=True, sort_keys=False), encoding="utf-8")
    queries = suggest_queries(Profile(draft))
    print(f"Rascunho salvo em {out_path} (revise e confirme as skills antes de usar).")
    print("Queries sugeridas:", ", ".join(queries) or "-")


def cmd_import_url(ctx, a):
    rep, parsed = import_from_url(ctx.db, ctx.profile, build_fetcher(ctx.settings), a.url)
    print(f"{rep.new} nova(s) | {rep.duplicates} duplicada(s) | {parsed.get('title')} @ {parsed.get('company')}")


def cmd_gaps(ctx, a):
    rows = market_gaps(ctx.db, min_score=a.min_score, include_demo=not a.no_demo, top_n=a.top)
    if not rows:
        print("Nenhuma lacuna registrada nas vagas.")
        return
    for name, cnt, pct in rows:
        print(f"- {name}: {cnt} vaga(s) ({pct}%)")


def cmd_check_postings(ctx, a):
    stats = check_postings(ctx.db, build_fetcher(ctx.settings), max_age_days=a.max_age_days, limit=a.limit)
    print(stats)


def cmd_research(ctx, a):
    from modules.company_research import discover_careers_links, suggested_queries, upsert_company
    from modules.recruiter_finder import contacts_from_official_page

    upsert_company(ctx.db, a.company, website=a.website)
    fetcher = build_fetcher(ctx.settings)
    links = discover_careers_links(fetcher, a.website)
    print("Links de carreiras:", links or "nenhum encontrado")
    if a.scan_careers:
        total = 0
        for link in links:
            try:
                ids = contacts_from_official_page(ctx.db, fetcher, a.company, link, opportunity_id=a.opp)
                print(f"  [{link}] {len(ids)} contato(s)")
                total += len(ids)
            except Exception as exc:
                print(f"  [{link}] erro: {type(exc).__name__}")
        print(f"Total de contatos encontrados: {total}")
    print("Consultas manuais sugeridas:")
    for q in suggested_queries(a.company):
        print(" -", q)


def cmd_kit(ctx, a):
    from modules.application_kit import build_kit

    opp = ctx.db.get("opportunities", a.opp)
    if not opp:
        raise OutreachError(f"oportunidade {a.opp} não encontrada")
    resume_text = None
    attach = ctx.outreach.attachment_for(opp.get("area"))
    if attach and Path(attach).suffix.lower() == ".pdf" and Path(attach).exists():
        resume_text = extract_pdf_text(attach)
    kit = build_kit(ctx.profile, opp, resume_text=resume_text, ai=ctx.ai)
    print(f"=== NOTA LINKEDIN ({len(kit.linkedin_note)}/300) ===\n{kit.linkedin_note}\n")
    print(f"=== MENSAGEM LINKEDIN ({len(kit.linkedin_message)}/800) ===\n{kit.linkedin_message}\n")
    print("=== RESPOSTAS DE FORMULÁRIO ===")
    for q, ans in kit.form_answers.items():
        print(f"\nP: {q}\nR: {ans}")
    print("\n=== ATS ===")
    for k, vals in kit.ats.items():
        print(f"- {k}: {', '.join(vals) or '-'}")
    print("\n=== CHECKLIST ===")
    for c in kit.checklist:
        print(f"- {c}")
    if kit.errors:
        print("\nERROS:", "; ".join(kit.errors))


def cmd_import_jobs(ctx, a):
    rep = ingest(ctx.db, ctx.profile, read_csv_jobs(a.csv), source="csv")
    print(f"{rep.new} novas | {rep.duplicates} duplicadas")


def cmd_add_job(ctx, a):
    desc = Path(a.description_file).read_text(encoding="utf-8") if a.description_file else a.description or ""
    rep = import_pasted(ctx.db, ctx.profile, a.title, a.company, desc, a.url or "", a.location or "")
    print(f"{rep.new} nova(s) | {rep.duplicates} duplicada(s)")


def cmd_fetch_jobs(ctx, a):
    from modules.jobs_runner import fetch_all

    for line in fetch_all(ctx):
        print(line)


def cmd_rescore(ctx, a):
    print(f"{rescore_all(ctx.db, ctx.profile)} vagas recalculadas")
    if ctx.settings.semantic_backend != "none":
        from modules.semantic_reranker import build_embedder, rerank_opportunities

        try:
            embedder = build_embedder(ctx.settings)
            if embedder is not None:
                stats = rerank_opportunities(ctx.db, ctx.profile, embedder, weight=ctx.settings.semantic_weight)
                print(f"Re-ranking semântico ({stats['backend']}): {stats['atualizadas']} vaga(s) atualizada(s), média={stats['media_semantica']}")
        except ImportError as exc:
            print(f"[AVISO] Re-ranking semântico ignorado: {exc}")


def cmd_rerank(ctx, a):
    from modules.semantic_reranker import build_embedder, rerank_opportunities

    backend = a.backend or (ctx.settings.semantic_backend if ctx.settings.semantic_backend != "none" else "auto")
    weight = ctx.settings.semantic_weight if a.weight is None else a.weight
    embedder = build_embedder(ctx.settings, backend_override=backend)
    if embedder is None:
        print("Re-ranking semântico desativado (--backend none).")
        return
    stats = rerank_opportunities(ctx.db, ctx.profile, embedder, weight=weight, include_demo=not a.no_demo)
    print(
        f"Re-ranking concluído | backend: {stats['backend']} | peso: {stats['peso']} | "
        f"vagas: {stats['atualizadas']} | média semântica: {stats['media_semantica']}"
    )
    top = ctx.db.query(
        "SELECT id, title, company, score, semantic_score, combined_score FROM opportunities "
        "WHERE combined_score IS NOT NULL"
        + (" AND is_demo = 0" if a.no_demo else "")
        + " ORDER BY combined_score DESC LIMIT 5"
    )
    for r in top:
        print(f"  #{r['id']} [{r['combined_score']:.1f}] (det {r['score']:.1f} | sem {r['semantic_score']:.1f}) {r['title']} — {r['company']}")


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
    from modules.jobs_runner import run_daily

    for line in run_daily(ctx):
        print(line)


def cmd_doctor(ctx, a):
    from modules.health import run_checks

    tag = {"ok": "OK", "warn": "WARN", "error": "ERROR"}
    for c in run_checks(ctx, call_ai=a.test_ai):
        print(f"[{tag.get(c.level, c.level)}] {c.name}: {c.detail}")


def cmd_eval_ai(ctx, a):
    from modules.ai_eval import run_ai_eval

    res = run_ai_eval(ctx.profile, ctx.ai, n=a.n, out_path=Path(a.out))
    if not res["ran"]:
        print(f"Avaliação de IA ignorada: {res['reason']}.")
        return
    print(
        f"Total: {res['total']} | IA aceita: {res['ai_accepted']} ({res['ai_accepted_pct']}%) | "
        f"Reprovada nos guardrails: {res['guardrail_rejected']} ({res['guardrail_rejected_pct']}%) | "
        f"Falhas IA: {res['ai_failed']} ({res['ai_failed_pct']}%) | "
        f"Saída limpa: {res['clean_final']} ({res['clean_final_pct']}%)"
    )
    print(f"Relatório salvo em {res['report_path']}")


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
    p = add("onboard", cmd_onboard, "gera rascunho de profile.yaml a partir de um currículo PDF")
    p.add_argument("--pdf", required=True); p.add_argument("--out", default="profile.draft.yaml")
    p.add_argument("--use-ai", action="store_true")
    add("import-url", cmd_import_url, "importa uma vaga a partir de sua URL").add_argument("url")
    p = add("gaps", cmd_gaps, "lista competências mais ausentes nas vagas salvas")
    p.add_argument("--min-score", type=float, default=0); p.add_argument("--no-demo", action="store_true"); p.add_argument("--top", type=int, default=15)
    p = add("check-postings", cmd_check_postings, "verifica se as URLs das vagas ainda estão abertas")
    p.add_argument("--max-age-days", type=int, default=3); p.add_argument("--limit", type=int, default=30)
    p = add("research", cmd_research, "descobre links de carreiras e contatos no site oficial da empresa")
    p.add_argument("--company", required=True); p.add_argument("--website", required=True)
    p.add_argument("--opp", type=int); p.add_argument("--scan-careers", action="store_true")
    add("kit", cmd_kit, "gera kit de candidatura para vagas sem e-mail").add_argument("--opp", type=int, required=True)
    add("import-jobs", cmd_import_jobs, "importa vagas de um CSV").add_argument("csv")
    p = add("add-job", cmd_add_job, "cadastra uma vaga colando a descrição")
    p.add_argument("--title", required=True); p.add_argument("--company", required=True)
    p.add_argument("--url"); p.add_argument("--location"); p.add_argument("--description"); p.add_argument("--description-file")
    add("fetch-jobs", cmd_fetch_jobs, "busca nas fontes do watchlist.yaml")
    add("rescore", cmd_rescore, "recalcula pontuações")
    p = add("rerank", cmd_rerank, "re-ranqueia vagas usando embeddings semânticos locais")
    p.add_argument("--backend", choices=["auto", "tfidf", "fastembed", "sentence_transformers", "ollama", "none"])
    p.add_argument("--weight", type=float)
    p.add_argument("--no-demo", action="store_true")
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
    add("doctor", cmd_doctor, "verifica saúde da configuração").add_argument("--test-ai", action="store_true")
    p = add("eval-ai", cmd_eval_ai, "avalia IA + guardrails em vagas demo e com prompt injection")
    p.add_argument("--n", type=int, default=6); p.add_argument("--out", default="data/eval_report.md")
    add("seed-demo", cmd_seed_demo, "carrega dados fictícios (simulação)")
    add("purge-demo", cmd_purge_demo, "remove dados fictícios")
    add("export", cmd_export, "exporta CSVs").add_argument("--dir", default="data/export")
    add("status", cmd_status, "indicadores")
    return ap


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass
    args = build_parser().parse_args(argv)
    ctx = build_context()
    try:
        args.fn(ctx, args)
    except OutreachError as exc:
        print(f"BLOQUEADO: {exc}", file=sys.stderr)
        return 2
    finally:
        ctx.db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
