from __future__ import annotations

import streamlit as st

from dashboard.common import include_demo, jload, mode_banner
from database.models import CRM_STATUSES
from modules.job_matcher import CRITERIA_LABELS
from modules.job_search import decode_csv_bytes, import_pasted, ingest, read_csv_text
from modules.outreach import OutreachError
from modules.recruiter_finder import contacts_from_job_posting, sendable, set_crm
from modules.skill_extractor import AREA_LABELS, display_name


def render(ctx) -> None:
    st.title("Oportunidades")
    mode_banner(ctx)
    _importer(ctx)

    df = ctx.db.dataframe(
        "SELECT id, score, semantic_score, combined_score, score_label, title, company, location, modality, seniority, area, salary_text, crm_status, "
        "passes_filters, filter_reason, found_at, posting_status, url, is_demo FROM opportunities"
        + ("" if include_demo() else " WHERE is_demo = 0"))
    if df.empty:
        st.info("Nenhuma vaga cadastrada. Use a seção de importação acima.")
        return

    c1, c2, c3, c4 = st.columns(4)
    areas = c1.multiselect("Área", sorted(df["area"].dropna().unique()), format_func=lambda a: f"{a} — {AREA_LABELS.get(a, a)}", help="Filtra por área-alvo classificada automaticamente.")
    companies = c2.multiselect("Empresa", sorted(df["company"].unique()), help="Filtra por uma ou mais empresas.")
    seniors = c3.multiselect("Senioridade", sorted(df["seniority"].dropna().unique()), help="Filtra por nível detectado (estágio, trainee, júnior, pleno, sênior).")
    modalities = c4.multiselect("Modalidade", sorted(df["modality"].dropna().unique()), help="Filtra por remota, híbrida ou presencial.")
    c5, c6, c7 = st.columns(3)
    loc = c5.text_input("Localização contém", help="Busca textual sem diferenciar maiúsculas/minúsculas na localização.")
    min_score = c6.slider("Compatibilidade mínima", 0, 100, 0, help="Mostra apenas vagas com score igual ou superior a este valor.")
    only_ok = c7.checkbox("Ocultar vagas fora dos meus filtros (senioridade/local)", value=True, help="Oculta vagas bloqueadas pelas preferências do profile.yaml.")

    view = df
    if areas: view = view[view["area"].isin(areas)]
    if companies: view = view[view["company"].isin(companies)]
    if seniors: view = view[view["seniority"].isin(seniors)]
    if modalities: view = view[view["modality"].isin(modalities)]
    if loc: view = view[view["location"].fillna("").str.contains(loc, case=False)]
    view = view[view["score"] >= min_score]
    if only_ok: view = view[view["passes_filters"] == 1]
    has_semantic = "combined_score" in view.columns and view["combined_score"].notna().any()
    if has_semantic:
        sort_choice = st.selectbox(
            "Ordenar por",
            ["Score híbrido (determinístico + semântico)", "Score determinístico"],
            help="Quando o re-ranking semântico já foi executado, você pode alternar entre o score híbrido e o determinístico.",
        )
        if sort_choice.startswith("Score híbrido"):
            view = view.assign(_sort_key=view["combined_score"].fillna(view["score"])).sort_values("_sort_key", ascending=False).drop(columns=["_sort_key"])
        else:
            view = view.sort_values("score", ascending=False)
    else:
        view = view.sort_values("score", ascending=False)

    st.caption(f"{len(view)} de {len(df)} vagas")
    ev = st.dataframe(
        view.drop(columns=["passes_filters", "is_demo"]), hide_index=True,
        on_select="rerun", selection_mode="single-row", key="opp_table",
        column_config={
            "url": st.column_config.LinkColumn("Link oficial"),
            "score": st.column_config.NumberColumn("Score", format="%.1f"),
            "semantic_score": st.column_config.NumberColumn("Semântico", format="%.1f"),
            "combined_score": st.column_config.NumberColumn("Híbrido", format="%.1f"),
        },
    )

    st.subheader("Detalhes e ações")
    ids = list(view["id"])
    if not ids:
        return
    sel_rows = list(getattr(getattr(ev, "selection", None), "rows", None) or [])
    sel_idx = sel_rows[0] if sel_rows and 0 <= sel_rows[0] < len(ids) else 0
    labels = {int(r.id): f"[{r.score:.0f} - {r.score_label}] {r.title} — {r.company}" for r in view.itertuples()}
    oid = int(st.selectbox("Vaga", ids, index=sel_idx, format_func=lambda i: labels[int(i)]))
    opp = ctx.db.get("opportunities", oid)
    st.markdown(f"**{opp['title']}** · {opp['company']} · {opp['location'] or '—'} · {opp['modality']} · {opp['seniority']}")
    st.write(f"**{opp['score']}/100 — {opp['score_label']}**")
    if opp.get("semantic_score") is not None:
        st.caption(
            f"Score determinístico: {opp['score']}/100 · "
            f"Similaridade semântica: {opp['semantic_score']}/100 · "
            f"Score híbrido: {opp.get('combined_score')}/100"
        )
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
    _company_research_expander(ctx, opp)
    _contact_form(ctx, opp)

    contacts = ctx.db.query("SELECT * FROM contacts WHERE company_key = ? ORDER BY id", [opp["company_key"]])
    usable = [c for c in contacts if sendable(c)[0]]
    if not usable:
        st.info("Sem contato com e-mail verificável para esta empresa. Registre o link/formulário oficial ou um contato com fonte.")
        _application_kit_section(ctx, opp)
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
    _application_kit_section(ctx, opp)


def _company_research_expander(ctx, opp) -> None:
    from bootstrap import build_fetcher
    from modules.company_research import (
        RobotsDisallowed,
        discover_careers_links,
        suggested_queries,
        upsert_company,
    )
    from modules.recruiter_finder import contacts_from_official_page

    oid = opp["id"]
    with st.expander("Pesquisar site oficial da empresa"):
        website = st.text_input("URL do site oficial da empresa", key=f"site_{oid}", placeholder="https://empresa.com.br")
        links_key = f"career_links_{oid}"
        if st.button("Buscar links de carreiras", key=f"find_careers_{oid}") and website.strip():
            try:
                upsert_company(ctx.db, opp["company"], website=website.strip())
                fetcher = build_fetcher(ctx.settings)
                links = discover_careers_links(fetcher, website.strip())
                st.session_state[links_key] = links
                if not links:
                    st.info("Nenhum link de carreiras encontrado na página inicial.")
            except RobotsDisallowed:
                st.error("robots.txt não permite leitura automática deste site.")
            except Exception as exc:
                st.error(f"Erro ao pesquisar site ({type(exc).__name__}): {exc}")

        for i, link in enumerate(st.session_state.get(links_key, [])):
            lc, rc = st.columns([4, 1])
            lc.write(link)
            if rc.button("Ler esta página", key=f"scan_career_{oid}_{i}"):
                try:
                    upsert_company(ctx.db, opp["company"], website=website.strip() or "", careers_url=link)
                    ids = contacts_from_official_page(
                        ctx.db, build_fetcher(ctx.settings), opp["company"], link, opportunity_id=oid
                    )
                    st.success(f"{len(ids)} contato(s) encontrado(s) em {link}.") if ids else st.info("Nenhum e-mail publicado nesta página.")
                except RobotsDisallowed:
                    st.error(f"robots.txt bloqueou leitura de {link}.")
                except Exception as exc:
                    st.error(f"Erro ao ler página ({type(exc).__name__}): {exc}")

        st.caption("Sugestões para pesquisa manual:")
        for q in suggested_queries(opp["company"], AREA_LABELS.get(opp.get("area") or "X", "tecnologia")):
            st.code(q, language=None)


def _application_kit_section(ctx, opp) -> None:
    from pathlib import Path

    from modules.application_kit import build_kit
    from modules.resume_analyzer import extract_pdf_text

    with st.expander("Kit de candidatura (vagas sem e-mail)"):
        resume_text = None
        attach = ctx.outreach.attachment_for(opp.get("area"))
        if attach and Path(attach).suffix.lower() == ".pdf" and Path(attach).exists():
            try:
                resume_text = extract_pdf_text(attach)
            except Exception:
                resume_text = None
        try:
            kit = build_kit(ctx.profile, opp, resume_text=resume_text, ai=ctx.ai)
        except ValueError as exc:
            st.warning(str(exc))
            return
        if kit.errors:
            st.error("Alertas de guardrails no kit: " + "; ".join(kit.errors))
        st.markdown(f"**Nota de conexão LinkedIn** ({len(kit.linkedin_note)}/300 chars)")
        st.code(kit.linkedin_note, language=None)
        st.markdown(f"**Mensagem LinkedIn / InMail** ({len(kit.linkedin_message)}/800 chars)")
        st.code(kit.linkedin_message, language=None)
        st.markdown("**Respostas sugeridas para formulário**")
        for q, ans in kit.form_answers.items():
            st.write(f"*{q}*")
            st.code(ans, language=None)
        st.markdown("**Comparação ATS**")
        st.write("Na vaga e no currículo: " + (", ".join(kit.ats["na_vaga_e_no_curriculo"]) or "—"))
        st.write("No perfil, mas fora do currículo: " + (", ".join(kit.ats["no_perfil_mas_fora_do_curriculo"]) or "—"))
        st.write("Lacunas: " + (", ".join(kit.ats["lacunas"]) or "—"))
        st.markdown("**Checklist**")
        for item in kit.checklist:
            st.write(f"- {item}")
        if st.button("Marquei como candidatura enviada via portal", key=f"portal_done_{opp['id']}"):
            set_crm(ctx.db, opp["id"], "Candidatura via portal", "Acompanhar retorno pelo portal")
            ctx.db.event("opportunity", opp["id"], "candidatura_portal", "marcada manualmente no dashboard")
            st.success("Status atualizado para 'Candidatura via portal'.")
            st.rerun()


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
    with st.expander("Importar vagas (URL, CSV ou colar descrição)"):
        with st.form("import_url_form"):
            job_url = st.text_input("Colar link da vaga (respeita robots.txt)")
            if st.form_submit_button("Importar por URL") and job_url.strip():
                from bootstrap import build_fetcher
                from modules.company_research import RobotsDisallowed
                from modules.job_import import import_from_url

                try:
                    rep, parsed = import_from_url(ctx.db, ctx.profile, build_fetcher(ctx.settings), job_url.strip())
                    if rep.new:
                        st.success(f"Importada: {parsed.get('title')} — {parsed.get('company')}")
                    elif rep.duplicates:
                        st.info("Essa vaga já estava cadastrada (duplicada).")
                    else:
                        st.warning("Página lida, mas título ou empresa não foram encontrados. Use o formulário abaixo.")
                except RobotsDisallowed as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"Falha ao importar URL ({type(exc).__name__}): {exc}")
        up = st.file_uploader("CSV com colunas: cargo, empresa, local, link, descrição", type=["csv"])
        if up is not None and st.button("Importar CSV", help="Aceita arquivos UTF-8, UTF-8 BOM ou Windows-1252 (Excel)."):
            rep = ingest(ctx.db, ctx.profile, read_csv_text(decode_csv_bytes(up.getvalue())), source="csv")
            st.success(f"{rep.new} nova(s), {rep.duplicates} duplicada(s).")
        with st.form("paste_job"):
            title = st.text_input("Cargo"); company = st.text_input("Empresa")
            location = st.text_input("Local"); url = st.text_input("Link oficial da vaga")
            desc = st.text_area("Descrição / requisitos")
            if st.form_submit_button("Cadastrar vaga") and title and company:
                rep = import_pasted(ctx.db, ctx.profile, title, company, desc, url, location)
                st.success(f"{rep.new} nova(s), {rep.duplicates} duplicada(s).")
