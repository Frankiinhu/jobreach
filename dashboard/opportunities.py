from __future__ import annotations

import tempfile

import streamlit as st

from database.models import CRM_STATUSES
from dashboard.common import include_demo, jload, mode_banner
from modules.job_matcher import CRITERIA_LABELS
from modules.job_search import import_pasted, ingest, read_csv_jobs
from modules.outreach import OutreachError
from modules.recruiter_finder import advance_crm, contacts_from_job_posting, sendable, set_crm
from modules.skill_extractor import AREA_LABELS, display_name


def render(ctx) -> None:
    st.title("Oportunidades")
    mode_banner(ctx)
    _importer(ctx)

    df = ctx.db.dataframe(
        "SELECT id, score, score_label, title, company, location, modality, seniority, area, salary_text, crm_status, "
        "passes_filters, filter_reason, found_at, posting_status, url, is_demo FROM opportunities"
        + ("" if include_demo() else " WHERE is_demo = 0"))
    if df.empty:
        st.info("Nenhuma vaga cadastrada. Use a seção de importação acima.")
        return

    c1, c2, c3, c4 = st.columns(4)
    areas = c1.multiselect("Área", sorted(df["area"].dropna().unique()), format_func=lambda a: f"{a} — {AREA_LABELS.get(a, a)}")
    companies = c2.multiselect("Empresa", sorted(df["company"].unique()))
    seniors = c3.multiselect("Senioridade", sorted(df["seniority"].dropna().unique()))
    modalities = c4.multiselect("Modalidade", sorted(df["modality"].dropna().unique()))
    c5, c6, c7 = st.columns(3)
    loc = c5.text_input("Localização contém")
    min_score = c6.slider("Compatibilidade mínima", 0, 100, 0)
    only_ok = c7.checkbox("Ocultar vagas fora dos meus filtros (senioridade/local)", value=True)

    view = df
    if areas: view = view[view["area"].isin(areas)]
    if companies: view = view[view["company"].isin(companies)]
    if seniors: view = view[view["seniority"].isin(seniors)]
    if modalities: view = view[view["modality"].isin(modalities)]
    if loc: view = view[view["location"].fillna("").str.contains(loc, case=False)]
    view = view[view["score"] >= min_score]
    if only_ok: view = view[view["passes_filters"] == 1]
    view = view.sort_values("score", ascending=False)

    st.caption(f"{len(view)} de {len(df)} vagas")
    st.dataframe(
        view.drop(columns=["passes_filters", "is_demo"]), hide_index=True,
        column_config={"url": st.column_config.LinkColumn("Link oficial"), "score": st.column_config.NumberColumn("Score", format="%.1f")},
    )

    st.subheader("Detalhes e ações")
    ids = list(view["id"])
    if not ids:
        return
    labels = {int(r.id): f"[{r.score:.0f}] {r.title} — {r.company}" for r in view.itertuples()}
    oid = int(st.selectbox("Vaga", ids, format_func=lambda i: labels[int(i)]))
    opp = ctx.db.get("opportunities", oid)
    st.markdown(f"**{opp['title']}** · {opp['company']} · {opp['location'] or '—'} · {opp['modality']} · {opp['seniority']}")
    st.write(f"**{opp['score']}/100 — {opp['score_label']}**")
    if opp["filter_reason"]:
        st.warning(f"Fora dos filtros: {opp['filter_reason']}")
    st.write(opp["justification"])
    st.bar_chart({CRITERIA_LABELS[k]: v for k, v in jload(opp["score_breakdown_json"], {}).items()})
    matched = [f"{display_name(m['skill'])}" for m in jload(opp["matched_json"])]
    missing = [display_name(s) for s in jload(opp["missing_json"])]
    st.write("**Correspondem:** " + (", ".join(matched) or "—"))
    st.write("**Ausentes / a desenvolver:** " + (", ".join(missing) or "—"))
    st.write(f"Fonte: {opp['source']} · identificada em {opp['found_at']} · situação: {opp['posting_status']}")
    if opp["url"]:
        st.link_button("Abrir vaga oficial", opp["url"])

    new_status = st.selectbox("Status no CRM", CRM_STATUSES, index=CRM_STATUSES.index(opp["crm_status"]))
    if st.button("Atualizar status") and new_status != opp["crm_status"]:
        set_crm(ctx.db, oid, new_status)
        st.rerun()

    st.markdown("#### Contatos")
    if st.button("Procurar e-mails publicados na descrição da vaga"):
        found = contacts_from_job_posting(ctx.db, oid)
        st.success(f"{len(found)} contato(s) com fonte verificável.") if found else st.info("Nenhum e-mail publicado no texto da vaga.")
    _contact_form(ctx, opp)

    contacts = ctx.db.query("SELECT * FROM contacts WHERE company_key = ? ORDER BY id", [opp["company_key"]])
    usable = [c for c in contacts if sendable(c)[0]]
    if not usable:
        st.info("Sem contato com e-mail verificável para esta empresa. Registre o link/formulário oficial ou um contato com fonte.")
        return
    cid = int(st.selectbox("Contato", [c["id"] for c in usable],
                           format_func=lambda i: next(f"{c['name'] or 'Recrutamento'} <{c['email']}> ({c['email_status']})" for c in usable if c["id"] == i)))
    k1, k2 = st.columns(2)
    kind = k1.selectbox("Tipo de e-mail", ["vaga", "espontanea", "encaminhamento"])
    lang = k2.selectbox("Idioma", ["pt", "en"], index=0 if opp["language"] != "en" else 1)
    if st.button("Gerar e-mail + rascunho (vai para aprovação)"):
        try:
            eid = ctx.outreach.prepare_email(cid, oid, kind, lang)
            st.success(f"E-mail {eid} preparado. Revise na página *Revisão de e-mails*.")
        except OutreachError as exc:
            st.error(str(exc))


def _contact_form(ctx, opp) -> None:
    with st.expander("Cadastrar contato manualmente (exige fonte)"):
        with st.form(f"contact_{opp['id']}"):
            name = st.text_input("Nome (opcional)")
            role = st.text_input("Cargo (opcional)")
            email = st.text_input("E-mail publicado (deixe vazio se só houver link/formulário)")
            link = st.text_input("Link profissional ou formulário oficial")
            source_url = st.text_input("URL da fonte onde o e-mail está publicado")
            attested = st.checkbox("Declaro que este e-mail está publicado na URL acima")
            if st.form_submit_button("Salvar contato"):
                from modules.recruiter_finder import add_contact
                cid, v = add_contact(ctx.db, opp["company"], name=name, role=role, email=email or None,
                                     source_type="manual_user_attested" if email else "official_form",
                                     source_url=source_url or link, attested=attested, profile_url=link,
                                     opportunity_id=opp["id"])
                st.success("Contato salvo.") if cid else st.error("; ".join(v.errors))
                for w in v.warnings:
                    st.warning(w)


def _importer(ctx) -> None:
    with st.expander("Importar vagas (CSV ou colar descrição)"):
        up = st.file_uploader("CSV com colunas: cargo, empresa, local, link, descrição", type=["csv"])
        if up is not None and st.button("Importar CSV"):
            with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as f:
                f.write(up.getvalue())
            rep = ingest(ctx.db, ctx.profile, read_csv_jobs(f.name), source="csv")
            st.success(f"{rep.new} nova(s), {rep.duplicates} duplicada(s).")
        with st.form("paste_job"):
            title = st.text_input("Cargo"); company = st.text_input("Empresa")
            location = st.text_input("Local"); url = st.text_input("Link oficial da vaga")
            desc = st.text_area("Descrição / requisitos")
            if st.form_submit_button("Cadastrar vaga") and title and company:
                rep = import_pasted(ctx.db, ctx.profile, title, company, desc, url, location)
                st.success(f"{rep.new} nova(s), {rep.duplicates} duplicada(s).")
