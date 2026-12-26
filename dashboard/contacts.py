from __future__ import annotations

import streamlit as st

from dashboard.common import include_demo, jload, mode_banner
from modules.recruiter_finder import SOURCE_TYPES, forget_contact, mark_do_not_contact


def render(ctx) -> None:
    st.title("Contatos")
    mode_banner(ctx)
    df = ctx.db.dataframe(
        "SELECT id, company AS empresa, name AS nome, role AS cargo, email, email_status AS procedencia, source_type AS tipo_fonte, "
        "source_url AS fonte, verified_at AS verificado_em, profile_url AS link_profissional, do_not_contact AS nao_contatar "
        "FROM contacts" + ("" if include_demo() else " WHERE is_demo = 0") + " ORDER BY id DESC")
    if df.empty:
        st.info("Nenhum contato. Cadastre pela página Oportunidades (cada e-mail precisa de fonte verificável).")
        return
    st.dataframe(df, hide_index=True, column_config={
        "fonte": st.column_config.LinkColumn("fonte"), "link_profissional": st.column_config.LinkColumn("link_profissional")})
    st.caption("Tipos de fonte aceitos para e-mails: " + "; ".join(f"{k} ({v})" for k, v in SOURCE_TYPES.items() if k != "official_form"))

    cid = int(st.selectbox("Contato", list(df["id"]), format_func=lambda i: f"#{i} — {df.set_index('id').loc[i, 'empresa']}"))
    c = ctx.db.get("contacts", cid)
    st.write(f"**Evidência registrada:** {c['evidence_snippet'] or '—'}")
    for w in jload(c["warnings"]):
        st.warning(w)
    a, b = st.columns(2)
    reason = a.text_input("Motivo (opcional)")
    if a.button("Marcar como NÃO contatar"):
        mark_do_not_contact(ctx.db, cid, reason)
        st.rerun()
    confirm = b.checkbox("Confirmo excluir este contato e seus e-mails (LGPD)")
    if b.button("Excluir contato") and confirm:
        forget_contact(ctx.db, cid)
        st.rerun()
