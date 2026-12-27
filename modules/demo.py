"""Dados 100% FICTÍCIOS para testar o sistema em modo de simulação."""
from __future__ import annotations

from modules.job_search import ingest
from modules.recruiter_finder import add_contact

DEMO_JOBS = [
    {"title": "Estágio em Análise de Dados", "company": "Empresa Fictícia Alfa", "location": "Recife, PE", "modality": "híbrida",
     "url": "https://example.com/demo/alfa-dados",
     "description": "Estudantes de Sistemas de Informação ou áreas correlatas. Requisitos: Python, Pandas e SQL. Diferencial: Power BI. Oferecemos mentoria e possibilidade de efetivação."},
    {"title": "Junior Backend Developer (Python)", "company": "Beta Software Demo", "location": "Remote", "modality": "remota",
     "url": "https://example.com/demo/beta-backend",
     "description": "We are looking for a junior developer with Python, FastAPI and REST APIs. Git required. Nice to have: Docker. You will work with our team on internal tools. English communication is required."},
    {"title": "Estágio em QA", "company": "Gama Sistemas Demo", "location": "Recife, PE", "modality": "presencial",
     "url": "https://example.com/demo/gama-qa",
     "description": "Cursando graduação em TI. Conhecimento em testes de software, Postman e APIs REST. Diferencial: Selenium ou Cypress. Treinamento oferecido."},
    {"title": "Desenvolvedor Python Sênior", "company": "Delta Tech Demo", "location": "Remoto", "modality": "remota",
     "url": "https://example.com/demo/delta-senior",
     "description": "6 anos de experiência com Python, Django, AWS e Kubernetes. Liderança técnica."},
    {"title": "AI Intern", "company": "Epsilon Labs Demo", "location": "Remote", "modality": "remota",
     "url": "https://example.com/demo/epsilon-ai",
     "description": "Currently enrolled in a CS or related program. Python, Pandas and scikit-learn. Machine learning fundamentals. Mentorship program with possible full-time conversion."},
    {"title": "Estágio em Desenvolvimento Mobile", "company": "Zeta Apps Demo", "location": "São Paulo, SP", "modality": "presencial",
     "url": "https://example.com/demo/zeta-mobile",
     "description": "Estudante de computação. React Native, TypeScript e APIs REST. Presencial em São Paulo."},
]
DEMO_CONTACTS = [  # (empresa, nome, e-mail, índice da vaga)
    ("Empresa Fictícia Alfa", "Ana Teste", "ana.teste@example.com", 0),
    ("Beta Software Demo", "Bruno Demo", "bruno.demo@example.com", 1),
    ("Epsilon Labs Demo", "", "talent@example.com", 4),
]


def seed_demo(ctx) -> dict:
    if not ctx.settings.is_simulation:
        raise RuntimeError("seed-demo só roda em GMAIL_MODE=simulation")
    rep = ingest(ctx.db, ctx.profile, DEMO_JOBS, source="demo", is_demo=True)
    ids = {j["url"]: None for j in DEMO_JOBS}
    for row in ctx.db.query("SELECT id, url FROM opportunities WHERE is_demo = 1"):
        ids[row["url"]] = row["id"]
    prepared: list[int] = []
    for company, name, email, idx in DEMO_CONTACTS:
        opp_id = ids[DEMO_JOBS[idx]["url"]]
        cid, _ = add_contact(ctx.db, company, name=name, role="Contato fictício", email=email,
                             source_type="manual_user_attested", source_url="https://example.com/demo",
                             attested=True, opportunity_id=opp_id, is_demo=True)
        if cid and len(prepared) < 2:
            try:
                prepared.append(ctx.outreach.prepare_email(cid, opp_id, "vaga"))
            except Exception:  # já existe rascunho de execuções anteriores
                pass
    return {"vagas_novas": rep.new, "duplicadas": rep.duplicates, "emails_preparados": prepared}


def purge_demo(ctx) -> dict:
    n_c = ctx.db.execute("DELETE FROM contacts WHERE is_demo = 1").rowcount
    n_o = ctx.db.execute("DELETE FROM opportunities WHERE is_demo = 1").rowcount
    return {"contatos": n_c, "vagas": n_o}
