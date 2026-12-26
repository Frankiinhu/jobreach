from __future__ import annotations

import streamlit as st

from dashboard.common import include_demo, mode_banner
from modules import reporting
from modules.skill_extractor import AREA_LABELS


def render(ctx) -> None:
    st.title("Relatórios")
    mode_banner(ctx)
    demo = include_demo()
    ov = reporting.overview(ctx.db, ctx.settings, demo)
    a, b, c, d = st.columns(4)
    a.metric("Oportunidades identificadas", ov["vagas_encontradas"])
    b.metric("Contatos realizados (enviados)", ov["emails_enviados"])
    c.metric("Respostas", ov["respostas_recebidas"])
    d.metric("Taxa de resposta", "—" if ov["taxa_resposta"] is None else f"{ov['taxa_resposta']}%")
    if ov["taxa_resposta"] is None:
        st.caption("Taxa de resposta aparece após o primeiro envio (calculada só com dados registrados; primeiros contatos).")

    st.subheader("Empresas com maior compatibilidade")
    top = ctx.db.dataframe(
        "SELECT company AS empresa, COUNT(*) AS vagas, ROUND(MAX(score),1) AS maior_score, ROUND(AVG(score),1) AS score_medio "
        "FROM opportunities WHERE passes_filters = 1" + ("" if demo else " AND is_demo = 0") +
        " GROUP BY company_key ORDER BY maior_score DESC LIMIT 10")
    st.dataframe(top, hide_index=True) if not top.empty else st.info("Sem dados.")

    st.subheader("Áreas com mais oportunidades")
    areas = reporting.jobs_by_area(ctx.db, demo)
    if areas:
        st.bar_chart({f"{r['area']} — {AREA_LABELS.get(r['area'], r['area'])}": r["vagas"] for r in areas})

    if st.button("Exportar CSVs para data/export"):
        for t in ("opportunities", "contacts", "emails"):
            n = ctx.db.export_csv(t, f"data/export/{t}.csv")
            st.write(f"{t}: {n} linhas")
