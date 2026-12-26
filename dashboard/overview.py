from __future__ import annotations

from datetime import date

import streamlit as st

from dashboard.common import include_demo, mode_banner
from modules import followup_manager, reporting


def render(ctx) -> None:
    st.title("Painel principal")
    mode_banner(ctx)
    ov = reporting.overview(ctx.db, ctx.settings, include_demo())
    rows = [
        [("Vagas encontradas", "vagas_encontradas"), ("Vagas compatíveis (≥70)", "vagas_compativeis"),
         ("Prioritárias (≥85)", "vagas_prioritarias"), ("Recrutadores identificados", "recrutadores_identificados")],
        [("E-mails preparados", "emails_preparados"), ("E-mails enviados", "emails_enviados"),
         ("Respostas recebidas", "respostas_recebidas"), ("Processos em andamento", "processos_em_andamento")],
    ]
    for row in rows:
        for col, (label, key) in zip(st.columns(4), row):
            col.metric(label, ov[key])

    q = ctx.outreach.remaining_quota()
    st.caption(f"Cota de envio — hoje: {q['hoje']} restantes (limite {ctx.settings.max_per_day}) · "
               f"últimos 7 dias: {q['semana']} restantes (limite {ctx.settings.max_per_week})")

    left, right = st.columns(2)
    with left:
        st.subheader("Oportunidades prioritárias")
        df = ctx.db.dataframe(
            "SELECT score AS score, title AS cargo, company AS empresa, location AS local, crm_status AS status "
            "FROM opportunities WHERE passes_filters = 1" + ("" if include_demo() else " AND is_demo = 0") +
            " ORDER BY score DESC LIMIT 10")
        if df.empty:
            st.info("Nenhuma vaga ainda. Importe vagas na página Oportunidades (ou rode `python cli.py seed-demo`).")
        else:
            st.dataframe(df, hide_index=True)
    with right:
        st.subheader("Ações pendentes")
        pending = ctx.db.query("SELECT id, subject FROM emails WHERE status IN ('aguardando_aprovacao','aprovado') ORDER BY id")
        st.write(f"**{len(pending)}** e-mail(s) aguardando sua revisão/envio (página *Revisão de e-mails*).")
        due = followup_manager.due_followups(ctx.db, ctx.settings, date.today())
        st.write(f"**{len(due)}** follow-up(s) elegível(is).")
        st.subheader("Funil (CRM)")
        by_status = reporting.jobs_by_status(ctx.db, include_demo())
        if by_status:
            st.bar_chart({r["crm_status"]: r["vagas"] for r in by_status})
