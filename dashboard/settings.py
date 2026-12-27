"""Página Configurações & Perfil: Onboarding PDF, edição de perfil/fontes, ações e saúde."""
from __future__ import annotations

import copy
import io
import shutil
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

from bootstrap import EXAMPLE_WATCHLIST_PATH, build_fetcher
from dashboard.common import mode_banner, status_text
from integrations.job_sources import load_watchlist
from modules import health, jobs_runner
from modules.job_search import rescore_all
from modules.posting_checker import check_postings
from modules.profile import LEVEL_LABEL, Profile
from modules.profile_builder import (
    apply_queries_to_watchlist,
    draft_profile_from_text,
    suggest_queries,
)
from modules.resume_analyzer import extract_pdf_text

SKILL_LEVELS = list(LEVEL_LABEL.keys())


def _is_demo_mode(ctx) -> bool:
    return bool(getattr(ctx.settings, "demo_mode", False))


def _save_profile_data(ctx, data: dict) -> str:
    new_profile = Profile(data)
    if _is_demo_mode(ctx):
        ctx.reload_profile(new_profile)
        n = rescore_all(ctx.db, ctx.profile)
        return f"Perfil atualizado apenas em memória (modo demonstração). {n} vaga(s) recalculada(s)."
    path = Path(ctx.settings.profile_path)
    if path.exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    ctx.reload_profile()
    n = rescore_all(ctx.db, ctx.profile)
    return f"Perfil salvo em {path} (backup .bak criado). {n} vaga(s) recalculada(s)."


def _load_watchlist_text(ctx) -> str:
    wl_path = Path(ctx.settings.watchlist_path)
    if wl_path.exists():
        return wl_path.read_text(encoding="utf-8")
    if EXAMPLE_WATCHLIST_PATH.exists():
        return EXAMPLE_WATCHLIST_PATH.read_text(encoding="utf-8")
    return "greenhouse: []\nlever: []\n"


def render(ctx) -> None:
    st.title("Configurações & Perfil")
    mode_banner(ctx)
    tab_onb, tab_prof, tab_src, tab_act, tab_health = st.tabs(
        ["Onboarding PDF", "Perfil", "Fontes", "Ações", "Saúde"]
    )
    with tab_onb:
        _render_onboarding(ctx)
    with tab_prof:
        _render_profile_editor(ctx)
    with tab_src:
        _render_sources_editor(ctx)
    with tab_act:
        _render_actions(ctx)
    with tab_health:
        _render_health(ctx)


def _render_onboarding(ctx) -> None:
    st.subheader("Gerar rascunho de perfil a partir do currículo (PDF)")
    if _is_demo_mode(ctx):
        st.info("Modo demonstração: salvar o perfil altera apenas esta sessão em memória.")
    up = st.file_uploader("Envie seu currículo em PDF", type=["pdf"], key="onboard_pdf")
    use_ai = st.checkbox(
        "Usar IA para estruturar rascunho",
        value=False,
        disabled=ctx.ai is None,
        help="Disponível quando um provedor de IA estiver configurado no .env.",
    )
    if up is not None and st.button("Analisar PDF"):
        try:
            text = extract_pdf_text(io.BytesIO(up.getvalue()))
            draft = draft_profile_from_text(text, ai=ctx.ai if use_ai else None)
            st.session_state["onboard_yaml"] = yaml.safe_dump(draft, allow_unicode=True, sort_keys=False)
            st.session_state["onboard_queries"] = suggest_queries(Profile(draft))
            st.success("Rascunho gerado! Revise cuidadosamente e confirme apenas competências reais.")
        except Exception as exc:
            st.error(f"Falha ao processar PDF ({type(exc).__name__}): {exc}")

    draft_yaml = st.session_state.get("onboard_yaml", "")
    if draft_yaml:
        edited = st.text_area("Rascunho YAML (revise antes de salvar)", draft_yaml, height=380, key="onboard_yaml_edit")
        if st.button("Salvar como profile.yaml"):
            try:
                data = yaml.safe_load(edited)
                if not isinstance(data, dict):
                    raise ValueError("O YAML precisa ser um mapeamento (dict).")
                msg = _save_profile_data(ctx, data)
                st.success(msg)
            except Exception as exc:
                st.error(f"YAML inválido ({type(exc).__name__}): {exc}")

        queries = st.session_state.get("onboard_queries", [])
        if queries:
            st.markdown("**Queries sugeridas para busca de vagas:**")
            st.write(", ".join(queries))
            if st.button("Aplicar queries sugeridas ao watchlist"):
                if _is_demo_mode(ctx):
                    st.info("Modo demonstração: gravação em watchlist.yaml desativada.")
                else:
                    try:
                        wl = load_watchlist(ctx.settings.watchlist_path)
                        if not wl and EXAMPLE_WATCHLIST_PATH.exists():
                            wl = yaml.safe_load(EXAMPLE_WATCHLIST_PATH.read_text(encoding="utf-8")) or {}
                        updated = apply_queries_to_watchlist(wl, queries)
                        wl_path = Path(ctx.settings.watchlist_path)
                        wl_path.write_text(yaml.safe_dump(updated, allow_unicode=True, sort_keys=False), encoding="utf-8")
                        st.success(f"Queries aplicadas em {wl_path}.")
                    except Exception as exc:
                        st.error(f"Erro ao atualizar watchlist ({type(exc).__name__}): {exc}")


def _render_profile_editor(ctx) -> None:
    st.subheader("Competências declaradas")
    if _is_demo_mode(ctx):
        st.info("Modo demonstração: alterações valem apenas para esta sessão em memória.")
    raw_skills = list(ctx.profile.data.get("skills", []))
    rows = [
        {
            "name": str(s.get("name", "")),
            "level": str(s.get("level", "familiaridade")),
            "confirmed": bool(s.get("confirmed", False)),
            "evidence": str(s.get("evidence", "")),
            "source": str(s.get("source", "")),
        }
        for s in raw_skills
        if isinstance(s, dict)
    ]
    df = pd.DataFrame(rows, columns=["name", "level", "confirmed", "evidence", "source"])
    edited_df = st.data_editor(
        df,
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "name": st.column_config.TextColumn("Competência", required=True),
            "level": st.column_config.SelectboxColumn("Nível", options=SKILL_LEVELS, required=True),
            "confirmed": st.column_config.CheckboxColumn("Confirmada"),
            "evidence": st.column_config.TextColumn("Evidência"),
            "source": st.column_config.TextColumn("Fonte"),
        },
        key="skills_editor",
    )
    if st.button("Salvar tabela de competências"):
        try:
            records = edited_df.to_dict(orient="records") if hasattr(edited_df, "to_dict") else rows
            new_skills = []
            for r in records:
                name = str(r.get("name") or "").strip().lower()
                if not name:
                    continue
                lvl = str(r.get("level") or "familiaridade")
                if lvl not in SKILL_LEVELS:
                    lvl = "familiaridade"
                new_skills.append({
                    "name": name,
                    "level": lvl,
                    "confirmed": bool(r.get("confirmed", False)),
                    "evidence": str(r.get("evidence") or ""),
                    "source": str(r.get("source") or "manual"),
                })
            data = copy.deepcopy(ctx.profile.data)
            data["skills"] = new_skills
            st.success(_save_profile_data(ctx, data))
        except Exception as exc:
            st.error(f"Erro ao salvar competências ({type(exc).__name__}): {exc}")

    with st.expander("Editar YAML completo do perfil"):
        current_yaml = yaml.safe_dump(ctx.profile.data, allow_unicode=True, sort_keys=False)
        raw_edit = st.text_area("profile.yaml", current_yaml, height=400, key="profile_raw_yaml")
        if st.button("Salvar YAML do perfil"):
            try:
                data = yaml.safe_load(raw_edit)
                if not isinstance(data, dict):
                    raise ValueError("O YAML precisa ser um mapeamento (dict).")
                st.success(_save_profile_data(ctx, data))
            except Exception as exc:
                st.error(f"YAML inválido ({type(exc).__name__}): {exc}")


def _render_sources_editor(ctx) -> None:
    st.subheader("Fontes de vagas (watchlist.yaml)")
    if _is_demo_mode(ctx):
        st.info("Modo demonstração: edição de watchlist.yaml em disco está desativada.")
        st.code(_load_watchlist_text(ctx), language="yaml")
        return
    wl_text = _load_watchlist_text(ctx)
    edited = st.text_area("Conteúdo do watchlist.yaml", wl_text, height=360, key="watchlist_yaml_edit")
    if st.button("Salvar watchlist.yaml"):
        try:
            data = yaml.safe_load(edited)
            if not isinstance(data, dict):
                raise ValueError("O watchlist precisa ser um mapeamento (dict).")
            wl_path = Path(ctx.settings.watchlist_path)
            wl_path.parent.mkdir(parents=True, exist_ok=True)
            wl_path.write_text(edited, encoding="utf-8")
            st.success(f"Salvo em {wl_path}.")
        except Exception as exc:
            st.error(f"YAML inválido ({type(exc).__name__}): {exc}")


def _render_actions(ctx) -> None:
    st.subheader("Ações manuais")
    c1, c2 = st.columns(2)
    if c1.button("Buscar vagas agora"):
        if _is_demo_mode(ctx):
            st.info("Modo demonstração: busca externa em rede desativada.")
        else:
            lines = jobs_runner.fetch_all(ctx)
            st.code("\n".join(lines), language=None)
    if c2.button("Recalcular pontuações"):
        n = rescore_all(ctx.db, ctx.profile)
        st.success(f"{n} vaga(s) recalculada(s).")

    c3, c4 = st.columns(2)
    if c3.button("Verificar respostas"):
        try:
            n = ctx.outreach.sync_replies()
            st.success(f"{n} resposta(s) nova(s).")
        except Exception as exc:
            st.error(f"Erro ao verificar respostas ({type(exc).__name__}): {exc}")
    if c4.button("Verificar vagas abertas"):
        if _is_demo_mode(ctx):
            st.info("Modo demonstração: verificação HTTP externa desativada.")
        else:
            try:
                stats = check_postings(ctx.db, build_fetcher(ctx.settings), limit=15, include_demo=False)
                st.success(f"Resultado: {stats}")
            except Exception as exc:
                st.error(f"Erro ao verificar vagas ({type(exc).__name__}): {exc}")

    if st.button("Executar rotina diária", help="Busca vagas, extrai contatos publicados, verifica URLs/respostas e atualiza o CRM. Nunca envia e-mails."):
        if _is_demo_mode(ctx):
            st.info("Modo demonstração: rotina diária sem chamadas externas.")
        else:
            lines = jobs_runner.run_daily(ctx)
            st.code("\n".join(lines), language=None)

    if st.button("Re-ranquear vagas (semântico local)", help="Combina o score determinístico com similaridade semântica local (TF-IDF offline ou embeddings opcionais)."):
        from modules.semantic_reranker import build_embedder, rerank_opportunities

        try:
            backend = None if ctx.settings.semantic_backend != "none" else "auto"
            embedder = build_embedder(ctx.settings, backend_override=backend)
            if embedder is not None:
                stats = rerank_opportunities(ctx.db, ctx.profile, embedder, weight=ctx.settings.semantic_weight)
                st.success(
                    f"Re-ranking concluído com backend `{stats['backend']}` "
                    f"(peso {stats['peso']}): {stats['atualizadas']} vaga(s), média semântica {stats['media_semantica']}."
                )
        except ImportError as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"Erro no re-ranking semântico ({type(exc).__name__}): {exc}")


def _render_health(ctx) -> None:
    st.subheader("Diagnóstico de saúde")
    checks = st.session_state.get("health_checks_result") or health.run_checks(ctx)
    if st.button("Testar conexão com IA", help="Faz uma chamada JSON mínima ao provedor de IA configurado no .env."):
        checks = health.run_checks(ctx, call_ai=True)
        st.session_state["health_checks_result"] = checks
    for c in checks:
        label = status_text(c.level)
        st.write(f"{label} **{c.name}:** {c.detail}")
