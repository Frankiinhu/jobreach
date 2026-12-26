# Job Outreach Automation

Assistente pessoal de prospecção profissional: lê o seu perfil, encontra e pontua vagas (estágio/trainee/júnior),
registra recrutadores **com fonte verificável**, gera e-mails personalizados (PT/EN), cria rascunhos no Gmail e
só envia **depois da sua aprovação explícita**. Inclui CRM local, follow-ups controlados e dashboard.

> **Princípio central:** qualidade > quantidade. Nada é enviado sozinho, nenhum e-mail é "adivinhado",
> nenhuma competência fora do currículo entra nas mensagens.

## 1. Instalação (Windows)

1. Instale o Python 3.10+ (python.org, marcando *Add Python to PATH*).
2. Duplo clique em `scripts\setup_windows.bat` (cria o ambiente virtual, instala dependências, cria `.env`, inicializa o banco).
3. Edite **`profile.yaml`** (veja a seção 2) e **`.env`**.
4. `scripts\run_dashboard.bat` abre o dashboard (Streamlit).

Linux/macOS: `python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && cp .env.example .env && python cli.py init && streamlit run app.py`

Teste primeiro com dados fictícios: `python cli.py seed-demo` (só em modo simulação). Remova depois com `python cli.py purge-demo`.

## 2. O que você precisa preencher / confirmar

| Onde | O quê |
|---|---|
| `profile.yaml → identity.linkedin_url` | URL do LinkedIn |
| `profile.yaml → identity.github_url` | URL do GitHub |
| `profile.yaml → identity.portfolio_url` | opcional |
| `profile.yaml → skills[].level` | **Revise os níveis**: foram inferidos do currículo (`pratica_profissional`, `pratica_projeto`, `familiaridade`, `academico`) |
| `profile.yaml → skills: redis, react` | Estão com `confirmed: false`: aparecem no briefing, mas **não no PDF**. Só mude para `true` se forem reais |
| `profile.yaml → experience.end` | O PDF indica término em 07/2026 na Cultura Inglesa. Confirme |
| `.env → GMAIL_MODE` | começa em `simulation` (recomendado) |

A data de nascimento do PDF **não** é usada nem armazenada. Após editar o perfil: `E:\Users\Francisco\Codes\job_outreach_automation\README.md`.

## 3. Modos de e-mail (`GMAIL_MODE`)

| Modo | Rascunhos | Envio |
|---|---|---|
| `simulation` (padrão) | simulados, locais | simulado, locais |
| `drafts` | **reais** no seu Gmail | **bloqueado** |
| `live` | reais | **somente e-mails aprovados** |

Tetos fixos: **5 e-mails/dia e 20/semana (janela móvel de 7 dias)**. O `.env` só pode reduzir esses valores.
Contatos de demonstração nunca são enviados em modo `live`.

## 4. Configurar a Gmail API (OAuth 2.0)

Nunca utilizar a senha do Gmail. O sistema usa OAuth e guarda o token localmente em `secrets/token.json` (ignorado pelo Git).

1. Acesse console.cloud.google.com e crie um projeto.
2. *APIs e serviços → Biblioteca* → ative a **Gmail API**.
3. *Tela de consentimento OAuth* (Google Auth Platform): tipo **Externo**; adicione **o seu próprio e-mail como usuário de teste**.
4. *Credenciais → Criar credenciais → ID do cliente OAuth* → tipo **App para computador**. Baixe o JSON e salve como `secrets/client_secret.json`.
5. No `.env`: `GMAIL_MODE=drafts` (para testar com rascunhos reais). Rode `python cli.py init`; o navegador abrirá para você autorizar.
6. Escopos usados: `gmail.compose` (rascunhos/envio) e `gmail.readonly` (detectar respostas nas threads que o sistema enviou).

Observações: (a) com o app em modo *Testing*, o Google expira a autorização em **7 dias**; basta autenticar de novo
(apague `secrets/token.json`). (b) Você verá um aviso de "app não verificado": é o seu próprio app, em uso pessoal.
(c) O uso da Gmail API não tem custo, sujeito às cotas do Google.

## 5. Fluxo de uso

```
python cli.py profile --pdf "Curriculo.pdf"     # matriz de cargos + conferência PDF x perfil
python cli.py import-jobs data/vagas.csv        # ou add-job / dashboard / fetch-jobs
python cli.py contacts-from-posting --opp 12    # e-mails PUBLICADOS na descrição da vaga
python cli.py add-contact --company "X" --email rh@x.com --source-url https://x.com/carreiras --attested
python cli.py prepare --contact 3 --opp 12      # gera e-mail + rascunho (aguarda aprovação)
python cli.py review                            # lista pendentes
python cli.py approve 7                         # você aprova
python cli.py send 7                            # só envia se aprovado + limites + modo
python cli.py replies                           # detecta respostas
python cli.py followups                         # elegíveis (7 dias úteis, sem resposta)
python cli.py followup 7                        # prepara (também exige aprovação)
python cli.py daily                             # rotina agendável; NUNCA envia
```

No dashboard: **Painel**, **Oportunidades** (filtros, scores, importação, geração de e-mail), **Contatos**,
**Revisão de e-mails** (editar/aprovar/descartar/enviar), **Relatórios**.

### Agendamento diário (Windows)
`scripts\schedule_daily_windows.bat` cria uma tarefa no Agendador de Tarefas (08:30) que executa `python cli.py daily`.
A rotina busca vagas, pontua, extrai contatos publicados, sincroniza respostas e atualiza o CRM. **Não envia e-mails.**

## 6. Fontes de vagas e custos

| Fonte | Custo / requisito | Observação |
|---|---|---|
| Importação CSV / colar descrição | grátis | Funciona para LinkedIn, Gupy, Vagas, Catho etc. (você copia a vaga) |
| Greenhouse Job Board API | grátis, sem chave | Informe o *board token* de cada empresa em `watchlist.yaml` |
| Lever Postings API | grátis, sem chave | Idem |
| Adzuna API (Brasil) | cadastro gratuito, `app_id`/`app_key`; camada gratuita limitada (≈1.000 chamadas/mês segundo fontes de terceiros — confirme no portal) | Descrições costumam vir resumidas; `ADZUNA_MAX_CALLS_PER_RUN` protege a cota |
| Claude (API Anthropic) | **pago por token**, separado da assinatura do Claude.ai | Opcional. Sem chave, usa só os modelos determinísticos |
| Gmail API | sem custo (cotas do Google) | ver seção 4 |

**Não há** scraping de LinkedIn, Indeed ou similares, nem automação de contas. Páginas institucionais só são lidas
quando você informa a URL, respeitando `robots.txt` e com pausa entre requisições.

## 7. Regras de contatos e de e-mails

* E-mail só é aceito se estiver **publicado em fonte legítima** (anúncio da vaga, página institucional) com a URL registrada,
  ou se **você atestar** com a URL da fonte. Padrões como `nome.sobrenome@empresa.com` são rejeitados.
* Sem e-mail verificável → contato "indisponível" + link/formulário oficial.
* Guardrails (valem também para texto gerado por IA): bloqueiam competências fora do perfil, "anexo" sem arquivo anexado,
  anos de experiência, números/resultados inventados, termos de senioridade, descrição errada da automação
  (ela *preparava a conferência*; não aprovava pagamentos) e placeholders.
* 1 primeiro contato e 1 follow-up por contato (travado também por índice único no banco).
* Resposta recebida cancela follow-ups; pedidos de não contato entram na lista de supressão; bounces não contam como resposta.
* LGPD: dados mínimos, exclusão de contato pelo dashboard (`forget_contact`), logs com redação de tokens/chaves.

## 8. Pontuação (0–100)

Técnica 30% · Senioridade 20% · Experiências/projetos 15% · Acadêmica 10% · Transferência 10% · Inglês 5% · Crescimento 10%.
Vagas pleno/sênior ficam limitadas a 54 (baixa prioridade). Localização/modalidade são **filtros** em `profile.yaml → preferences`.
Faixas: 85–100 excelente · 70–84 boa · 55–69 interessante com lacunas · <55 baixa prioridade.

## 9. Estrutura

```
app.py  cli.py  bootstrap.py  config.py  profile.yaml  watchlist.yaml
database/      db.py, models.py (SQLite criado automaticamente em data/outreach.db)
modules/       skill_extractor, profile, resume_analyzer, job_matcher, job_search, company_research,
               recruiter_finder, guardrails, email_generator, gmail_client, outreach, followup_manager,
               reporting, demo, logging_utils
integrations/  gmail/auth.py, job_sources/{greenhouse,lever,adzuna,base}.py, ai/claude_client.py
dashboard/     overview, opportunities, contacts, email_review, reports
scripts/       *.bat para Windows      tests/   suíte de testes
```

## 10. Testes

`python -m unittest discover -s tests -t .` (ou `pytest`). Cobrem: extração de competências, classificação, pontuação,
duplicidade, procedência de contatos, robots.txt, geração e guardrails de e-mail, rascunho, autorização de envio,
limites diário/semanal, follow-up, respostas/opt-out/bounce, relatórios e um smoke test do dashboard.

**Validação:** os testes usam Gmail simulado/serviço falso e HTTP falso. A integração real com Gmail, Adzuna,
Greenhouse, Lever e a API da Anthropic, e a renderização real do Streamlit, **não puderam ser executadas** no ambiente em
que o código foi escrito (sem rede). Faça o primeiro uso em `simulation` e depois `drafts`, antes de `live`.
