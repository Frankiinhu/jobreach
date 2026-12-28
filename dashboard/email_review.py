from __future__ import annotations

from datetime import date

import streamlit as st

from dashboard.common import include_demo, jload, mode_banner, selected_row_index
from modules import followup_manager
from modules.guardrails import count_words
from modules.outreach import OutreachError
from modules.utils import demo_clause


def render(ctx) -> None:
    st.title("Revisão de e-mails")
    mode_banner(ctx)
    demo = include_demo()
    d_clause = demo_clause(demo, "c.")
    q = ctx.outreach.remaining_quota()
    st.caption(f"Cota: {q['hoje']} envio(s) restantes hoje · {q['semana']} nos próximos 7 dias. Nada é enviado sem a sua aprovação.")

    rows = ctx.outreach.pending_emails(include_demo=demo)
    if not rows:
        st.info("Nenhum e-mail pendente.")
    else:
        row_labels = {r["id"]: f"#{r['id']} [{r['status']}] {r['ccompany']} — {r['subject'][:60]}" for r in rows}
        eid = int(st.selectbox("E-mail", list(row_labels), format_func=lambda i: row_labels[int(i)]))
        em = next(r for r in rows if r["id"] == eid)
        st.write(f"**Para:** {em['cname'] or 'Recrutamento'} <{em['cemail']}> · tipo: {em['kind']} · idioma: {em['language']} · "
                 f"anexo: {'sim' if em['attachment_path'] else 'não'}")
        for w in jload(em["warnings"]):
            st.warning(w)
        subject = st.text_input("Assunto", em["subject"], key=f"s{eid}")
        body = st.text_area("Corpo", em["body"], height=360, key=f"b{eid}")
        n_words = count_words(body)
        rep = ctx.outreach.preview_check(eid, subject, body)
        st.caption(f"Palavras (sem assinatura): {n_words} · Status dos guardrails: {'OK' if rep.ok else 'Com bloqueios'}")
        for err in rep.errors:
            st.error(err)
        for warn in rep.warnings:
            st.warning(warn)
        with st.expander("Prévia renderizada"), st.container(border=True):
            st.markdown(f"**Assunto:** {subject}")
            st.text(body)
        c1, c2, c3, c4 = st.columns(4)
        try:
            if c1.button("Salvar edição", help="Valida com guardrails, atualiza o rascunho e retorna o status para aprovação."):
                ctx.outreach.update_email(eid, subject, body)
                st.success("Salvo (volta para aprovação).")
                st.rerun()
            if c2.button("Aprovar", help="Registra aprovação explícita (valida guardrails e MX fora de simulação).") and em["status"] == "aguardando_aprovacao":
                if (subject, body) != (em["subject"], em["body"]):
                    ctx.outreach.update_email(eid, subject, body)
                ctx.outreach.approve(eid)
                st.rerun()
            if c3.button("Descartar", help="Remove o rascunho e marca como descartado."):
                ctx.outreach.discard(eid)
                st.rerun()
            if em["status"] == "aprovado":
                confirm = c4.checkbox("Confirmo o envio", help="Confirmação dupla antes do envio real ou simulado.")
                if c4.button("Enviar agora", help="Envia este e-mail aprovado respeitando os limites diário/semanal.") and confirm:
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
    due = followup_manager.due_followups(ctx.db, ctx.settings, date.today(), include_demo=demo)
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
        f"c.company AS empresa, e.subject AS assunto FROM emails e JOIN contacts c ON c.id = e.contact_id WHERE 1=1{d_clause} ORDER BY e.id DESC")
    if not hist.empty:
        ev_hist = st.dataframe(hist, hide_index=True, on_select="rerun", selection_mode="single-row", key="email_hist_table")
        sel_pos = selected_row_index(ev_hist, len(hist))
        if sel_pos is not None:
            sel_id = int(hist.iloc[sel_pos]["id"])
            detail = ctx.db.one(
                "SELECT e.*, c.name AS cname, c.email AS cemail, c.company AS ccompany "
                "FROM emails e JOIN contacts c ON c.id = e.contact_id WHERE e.id = ?",
                [sel_id],
            )
            if detail:
                with st.expander("Detalhes do e-mail selecionado no histórico", expanded=True):
                    st.write(f"**Para:** {detail['cname'] or 'Recrutamento'} <{detail['cemail']}> · **Empresa:** {detail['ccompany']}")
                    st.write(f"**Assunto:** {detail['subject']} · **Status:** {detail['status']}")
                    st.text(detail["body"])
                    if detail.get("reply_snippet"):
                        st.info(f"Resposta ({detail.get('reply_kind') or 'reply'}): {detail['reply_snippet']}")
