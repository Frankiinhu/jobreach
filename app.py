"""Dashboard Streamlit. Execute: streamlit run app.py"""
import streamlit as st

from bootstrap import build_context, build_demo_context
from config import load_settings
from dashboard import contacts, email_review, opportunities, overview, reports, settings
from dashboard.common import apply_accessibility
from modules import health

st.set_page_config(page_title="Prospecção profissional", page_icon="📬", layout="wide")


@st.cache_resource
def get_ctx():
    return build_context()


if load_settings().demo_mode:
    if "demo_ctx" not in st.session_state:
        st.session_state["demo_ctx"] = build_demo_context()
    ctx = st.session_state["demo_ctx"]
    st.sidebar.info("Demonstração interativa: dados fictícios em memória, nada sai deste navegador.")
else:
    ctx = get_ctx()

PAGES = {
    "Painel": overview.render,
    "Oportunidades": opportunities.render,
    "Contatos": contacts.render,
    "Revisão de e-mails": email_review.render,
    "Relatórios": reports.render,
    "Configurações & Perfil": settings.render,
}
page = st.sidebar.radio(
    "Navegação",
    list(PAGES),
    help="Escolha a seção do assistente. Use Tab e setas do teclado para navegar.",
)
st.sidebar.checkbox(
    "Incluir dados de demonstração",
    value=True,
    key="include_demo",
    help="Mostra ou oculta vagas e contatos fictícios criados por `seed-demo`.",
)
with st.sidebar.expander("Acessibilidade"):
    high_contrast = st.checkbox(
        "Alto contraste",
        value=False,
        key="a11y_high_contrast",
        help="Reforça bordas, links sublinhados e contraste preto sobre branco.",
    )
    large_text = st.checkbox(
        "Texto ampliado",
        value=False,
        key="a11y_large_text",
        help="Aumenta o tamanho da fonte e o espaçamento entre linhas.",
    )
apply_accessibility(high_contrast=high_contrast, large_text=large_text)

st.sidebar.caption(f"Modo: {ctx.settings.gmail_mode}")
checks = health.run_checks(ctx)
st.sidebar.caption(health.summary_badge(checks))
missing = ctx.profile.missing_identity_fields()
if missing:
    st.sidebar.warning("Preencha no profile.yaml: " + ", ".join(missing))
PAGES[page](ctx)
