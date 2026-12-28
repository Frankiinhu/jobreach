from __future__ import annotations

from pathlib import Path

import streamlit as st

from config import BASE_DIR
from dashboard.common import include_demo, mode_banner
from modules import reporting
from modules.resume_analyzer import market_gaps
from modules.skill_extractor import AREA_LABELS


def _fmt_rate(val) -> str:
    return "—" if val is None else f"{val}%"


def render(ctx) -> None:
    st.title("Relatórios")
    mode_banner(ctx)
    demo = include_demo()
    ov = reporting.overview(ctx.db, ctx.settings, demo)
    a, b, c, d = st.columns(4)
    a.metric("Oportunidades identificadas", ov["vagas_encontradas"])
    b.metric("Contatos realizados (enviados)", ov["emails_enviados"])
    c.metric("Respostas", ov["respostas_recebidas"])
    d.metric("Taxa de resposta", _fmt_rate(ov["taxa_resposta"]))
    if ov["taxa_resposta"] is None:
        st.caption("Taxa de resposta aparece após o primeiro envio (calculada só com dados registrados; primeiros contatos).")

    st.subheader("Funil de conversão")
    fn_rows = reporting.funnel(ctx.db, ctx.settings, demo)
    st.dataframe(
        [
            {
                "etapa": r["etapa"],
                "quantidade": r["quantidade"],
                "conv_etapa_anterior": _fmt_rate(r["conv_anterior_pct"]),
                "conv_topo": _fmt_rate(r["conv_topo_pct"]),
            }
            for r in fn_rows
        ],
        hide_index=True,
    )
    if any(r["quantidade"] > 0 for r in fn_rows):
        st.bar_chart({r["etapa"]: r["quantidade"] for r in fn_rows})

    st.subheader("Taxa de resposta por faixa de score")
    bands = reporting.response_by_score_band(ctx.db, ctx.settings, demo)
    if any(b_["enviados"] > 0 for b_ in bands):
        st.dataframe(
            [
                {
                    "faixa_score": r["faixa"],
                    "enviados": r["enviados"],
                    "respostas": r["respostas"],
                    "taxa_resposta": _fmt_rate(r["taxa_resposta"]),
                }
                for r in bands
            ],
            hide_index=True,
        )
        st.bar_chart({r["faixa"]: (r["taxa_resposta"] or 0.0) for r in bands if r["enviados"] > 0})
    else:
        st.info("Envie e-mails para comparar taxa de resposta por faixa de score.")

    st.subheader("Taxa de resposta por dimensão")
    col1, col2, col3 = st.columns(3)
    for col, (dim, title) in zip(
        (col1, col2, col3), (("area", "Por área"), ("language", "Por idioma"), ("kind", "Por tipo")), strict=True
    ):
        with col:
            st.markdown(f"**{title}**")
            rows = reporting.response_by(ctx.db, ctx.settings, dim, demo)
            if rows:
                st.dataframe(
                    [
                        {
                            "grupo": f"{r['grupo']} — {AREA_LABELS[r['grupo']]}" if dim == "area" and r["grupo"] in AREA_LABELS else r["grupo"],
                            "enviados": r["enviados"],
                            "respostas": r["respostas"],
                            "taxa": _fmt_rate(r["taxa_resposta"]),
                        }
                        for r in rows
                    ],
                    hide_index=True,
                )
            else:
                st.caption("Sem envios.")

    st.subheader("Empresas com maior compatibilidade")
    top = reporting.top_companies(ctx.db, n=10, include_demo=demo)
    if top:
        st.dataframe(
            [
                {
                    "empresa": r["company"],
                    "vagas": r["vagas"],
                    "maior_score": r["maior_score"],
                    "score_medio": r["score_medio"],
                }
                for r in top
            ],
            hide_index=True,
        )
    else:
        st.info("Sem dados.")

    st.subheader("Áreas com mais oportunidades")
    areas = reporting.jobs_by_area(ctx.db, demo)
    if areas:
        st.bar_chart({f"{r['area']} — {AREA_LABELS.get(r['area'], r['area'])}": r["vagas"] for r in areas})

    st.subheader("Lacunas de mercado (vagas salvas)")
    gaps = market_gaps(ctx.db, include_demo=demo)
    if gaps:
        st.dataframe(
            [{"competencia": name, "vagas": cnt, "percentual": f"{pct}%"} for name, cnt, pct in gaps],
            hide_index=True,
        )
    else:
        st.info("Sem lacunas registradas ainda.")

    st.subheader("Exportação de dados")
    export_dir = (
        (Path(ctx.settings.db_path).parent if ctx.settings.db_path != ":memory:" else BASE_DIR / "data")
        / "export"
    )
    if st.button(
        f"Exportar CSVs para {export_dir.name}",
        help="Salva opportunities.csv, contacts.csv e emails.csv em disco (UTF-8 com BOM para abrir bem no Excel).",
    ):
        for t in ("opportunities", "contacts", "emails"):
            n = ctx.db.export_csv(t, str(export_dir / f"{t}.csv"))
            st.write(f"{t}: {n} linhas ({export_dir / f'{t}.csv'})")

    dl_cols = st.columns(3)
    for col, table in zip(dl_cols, ("opportunities", "contacts", "emails"), strict=True):
        df_exp = ctx.db.dataframe(f"SELECT * FROM {table}")
        csv_bytes = df_exp.to_csv(index=False).encode("utf-8-sig")
        col.download_button(
            label=f"Baixar {table}.csv",
            data=csv_bytes,
            file_name=f"{table}.csv",
            mime="text/csv",
            help=f"Baixa a tabela {table} diretamente pelo navegador (funciona em Docker e nuvem).",
        )
