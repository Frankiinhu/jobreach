"""Dashboard Streamlit. Execute: streamlit run app.py"""
import streamlit as st

from bootstrap import build_context
from dashboard import contacts, email_review, opportunities, overview, reports

st.set_page_config(page_title="Prospecção profissional", page_icon="📬", layout="wide")


@st.cache_resource
def get_ctx():
    return build_context()


ctx = get_ctx()
PAGES = {
    "Painel": overview.render,
    "Oportunidades": opportunities.render,
    "Contatos": contacts.render,
    "Revisão de e-mails": email_review.render,
    "Relatórios": reports.render,
}
page = st.sidebar.radio("Navegação", list(PAGES))
st.sidebar.checkbox("Incluir dados de demonstração", value=True, key="include_demo")
st.sidebar.caption(f"Modo: {ctx.settings.gmail_mode}")
missing = ctx.profile.missing_identity_fields()
if missing:
    st.sidebar.warning("Preencha no profile.yaml: " + ", ".join(missing))
PAGES[page](ctx)
