from __future__ import annotations

from datetime import date

import streamlit as st

from dashboard.common import jload, mode_banner
from modules import followup_manager
from modules.outreach import OutreachError


def render(ctx) -> None:
    st.title("Revisão de e-mails")
    mode_banner(ctx)
    q = ctx.outreach.remaining_quota()
    st.caption(f"Cota: {q['hoje']} envio(s) restantes hoje · {q['semana']} nos próximos 7 dias. Nada é enviado sem a sua aprovação.")

    rows = ctx.db.query(
        "SELECT e.*, c.name AS cname, c.email AS cemail, c.company AS ccompany FROM emails e JOIN contacts c ON c.id = e.contact_id "
        "WHERE e.status IN ('aguardando_aprovacao','aprovado') ORDER BY e.id")
    if not rows:
        st.info("Nenhum e-mail pendente.")
    else:
        eid = int(st.selectbox("E-mail", [r["id"] for r in rows], format_func=lambda i: next(
            f"#{r['id']} [{r['status']}] {r['ccompany']} — {r['subject'][:60]}" for r in rows if r["id"] == i)))
        em = next(r for r in rows if r["id"] == eid)
        st.write(f"**Para:** {em['cname'] or 'Recrutamento'} <{em['cemail']}> · tipo: {em['kind']} · idioma: {em['language']} · "
                 f"anexo: {'sim' if em['attachment_path'] else 'não'}")
        for w in jload(em["warnings"]):
            st.warning(w)
        subject = st.text_input("Assunto", em["subject"], key=f"s{eid}")
        body = st.text_area("Corpo", em["body"], height=360, key=f"b{eid}")
        c1, c2, c3, c4 = st.columns(4)
        try:
            if c1.button("Salvar edição"):
                ctx.outreach.update_email(eid, subject, body)
                st.success("Salvo (volta para aprovação).")
                st.rerun()
            if c2.button("Aprovar") and em["status"] == "aguardando_aprovacao":
                if (subject, body) != (em["subject"], em["body"]):
                    ctx.outreach.update_email(eid, subject, body)
                ctx.outreach.approve(eid)
                st.rerun()
            if c3.button("Descartar"):
                ctx.outreach.discard(eid)
                st.rerun()
            if em["status"] == "aprovado":
                confirm = c4.checkbox("Confirmo o envio")
                if c4.button("Enviar agora") and confirm:
                    st.success(f"Resultado: {ctx.outreach.send(eid)}")
                    st.rerun()
        except OutreachError as exc:
            st.error(str(exc))

    st.divider()
    st.subheader("Respostas e follow-ups")
    if st.button("Verificar respostas"):
        try:
            st.success(f"{ctx.outreach.sync_replies()} resposta(s) nova(s).")
        except Exception as exc:
            st.error(f"Não foi possível verificar respostas ({type(exc).__name__}).")
    due = followup_manager.due_followups(ctx.db, ctx.settings, date.today())
    if not due:
        st.write("Nenhum follow-up elegível agora.")
    for r in due:
        left, right = st.columns([4, 1])
        left.write(f"#{r['id']} — {r['contact_name'] or r['contact_company']} (elegível desde {r['due_date']})")
        if right.button("Preparar follow-up", key=f"fu{r['id']}"):
            try:
                ctx.outreach.prepare_followup(r["id"])
                st.rerun()
            except OutreachError as exc:
                st.error(str(exc))

    st.subheader("Histórico")
    hist = ctx.db.dataframe(
        "SELECT e.id, e.kind AS tipo, e.status, e.sent_at AS enviado_em, e.simulated AS simulado, e.reply_detected AS resposta, "
        "c.company AS empresa, e.subject AS assunto FROM emails e JOIN contacts c ON c.id = e.contact_id ORDER BY e.id DESC")
    if not hist.empty:
        st.dataframe(hist, hide_index=True)
