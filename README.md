# JobReach — Automação Responsável de Prospecção de Vagas

[![CI](https://github.com/Frankiinhu/jobreach/actions/workflows/ci.yml/badge.svg)](https://github.com/Frankiinhu/jobreach/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B)
![Mypy](https://img.shields.io/badge/typing-mypy-2A6DB2)
![Tests](https://img.shields.io/badge/tests-pytest%20%2B%20adversarial-success)

Assistente local de prospecção profissional: transforma seu currículo em perfil estruturado, descobre e pontua vagas (estágio/trainee/júnior) com critério explicável (e **re-ranking semântico local** opcional), encontra contatos **com procedência verificável** (ou gera um **Kit de Candidatura ATS** quando não há e-mail), personaliza mensagens PT/EN com **guardrails anti-alucinação** e só envia via Gmail API **após aprovação humana explícita**.

> **Princípio central:** qualidade > quantidade. Nada é enviado sozinho, nenhum e-mail é "adivinhado",
> nenhuma competência ou métrica fora do perfil entra nas mensagens.

---

## Principais diferenciais

- **Onboarding guiado por currículo (PDF → YAML):** gera rascunho de perfil e sugere queries de busca automaticamente (determinístico ou com IA opcional sanitizada).
- **Motor multi-fonte sem scraping agressivo:** conectores oficiais/públicos para **Greenhouse**, **Lever**, **Ashby**, **SmartRecruiters**, **GitHub Issues** (`backend-br/vagas`, etc.), **Remotive**, **Adzuna** e importação por **URL (`schema.org/JobPosting`)**, CSV (UTF-8, BOM ou Excel `cp1252`) ou texto.
- **Pontuação híbrida explicável (0–100):** 7 critérios determinísticos ponderados, tratamento de negações (`"não é obrigatório Docker"`), lacunas de mercado sobre vagas reais, checagem periódica de vagas encerradas e **re-ranking semântico local opcional** (TF-IDF offline, `fastembed`, `sentence-transformers` ou `ollama`).
- **Descoberta ética + Kit ATS:** pesquisa páginas institucionais respeitando `robots.txt` e, quando a vaga não publica e-mail, gera nota/mensagem LinkedIn, respostas de formulário e comparação ATS.
- **IA Responsável (Optional LLM + Output Guardrails):** suporta **Anthropic Claude** ou qualquer endpoint **OpenAI-compatible** (Ollama local, OpenAI, Gemini). Toda saída passa por guardrails rígidos antes de virar rascunho.
- **Acessibilidade e portabilidade multi-OS:** instalador unificado para **Windows, Linux e macOS** (`scripts/setup.py`), suporte a UTF-8 no terminal Windows, download de CSV direto no navegador, **modo alto contraste**, **texto ampliado**, anel de foco por teclado (`:focus-visible`) e rótulos textuais explícitos (`[OK]`, `[AVISO]`, `[ERRO]`).
- **CRM local completo + Dashboard Streamlit:** Kanban de 5 colunas, seleção direta nas tabelas, prévia ao vivo com guardrails, edição visual de perfil/fontes, diagnóstico de saúde (`doctor`) e métricas de conversão (funil e taxa de resposta por faixa de score).

---

## Arquitetura

```mermaid
flowchart LR
    A["Fontes oficiais / URL / PDF"] --> B["Ingestão & Score Determinístico (0–100)"]
    B --> S["Re-ranking Semântico Local (opcional)"]
    S --> C["CRM Local (SQLite WAL + migrações v3)"]
    C --> D["Contatos com procedência (robots.txt)"]
    C --> E["Kit de Candidatura (LinkedIn + ATS)"]
    D --> F["Gerador Determinístico (PT/EN)"]
    F --> G["IA Opcional (Claude / OpenAI-compat)"]
    G --> H["Guardrails Anti-Alucinação & Anti-Injection"]
    H --> I["Aprovação Humana + Checagem MX"]
    I --> J["Gmail API OAuth2 (5/dia · 20/sem)"]
```

---

## Re-ranking Semântico Local (opcional)

O re-ranking semântico complementa a nota determinística usando apenas fatos **confirmados** do perfil (`confirmed: true`):

$$\text{score}_{\text{híbrido}} = (1 - w) \cdot \text{score}_{\text{det}} + w \cdot \text{score}_{\text{sem}}$$

- **Peso limitado:** `SEMANTIC_WEIGHT` é limitado a `[0.0, 0.40]` (padrão `0.20`), garantindo que o motor determinístico sempre tenha peso ≥ 60%.
- **Trava de senioridade preservada:** vagas `pleno`/`sênior` continuam limitadas a `SENIORITY_CAP = 54` mesmo com similaridade semântica máxima.
- **Backends suportados (`SEMANTIC_BACKEND`):**
  - `none` (padrão): desativado;
  - `tfidf`: 100% offline usando apenas stdlib Python (unigramas + bigramas, TF sublinear, IDF suave, L2);
  - `fastembed`: embeddings neurais locais via ONNX (sem PyTorch) — instale `pip install -r requirements-semantic.txt`;
  - `sentence_transformers`: embeddings neurais locais via PyTorch (opcional);
  - `ollama`: endpoint local `POST {SEMANTIC_BASE_URL}/api/embed` (padrão `nomic-embed-text`);
  - `auto`: tenta `fastembed` → `sentence_transformers` → fallback automático para `tfidf`.

```bash
python cli.py rerank --backend tfidf --weight 0.20
```

---

## IA Responsável & Guardrails

O pipeline aplica o padrão **Deterministic Core → Optional LLM Refinement → Strict Output Verification**:

- **Fatos fechados:** a IA recebe somente competências confirmadas (`confirmed: true`), projetos e experiências do seu `profile.yaml` — nunca o que está não confirmado.
- **Defesa contra Prompt Injection:** descrições externas de vagas são isoladas dentro de tags `<vaga>` e tratadas como dados não confiáveis.
- **Bloqueios automáticos (`modules/guardrails.py`):**
  - competências ausentes ou não confirmadas no perfil;
  - anos de experiência, percentuais, multiplicadores ou alegações de senioridade;
  - menção a "anexo" sem arquivo realmente anexado;
  - placeholders (`[NOME]`, `{empresa}`, `TODO`);
  - regras customizáveis por usuário (`guardrails.forbidden_claims` no `profile.yaml`);
  - **links ou e-mails externos** fora dos valores declarados em `identity`.
- **Fallback seguro:** se a IA falhar ou violar qualquer regra, o texto determinístico é mantido automaticamente.
- **Avaliação adversarial:** suíte parametrizada em `tests/fixtures/adversarial_emails.yaml` + comando `python cli.py eval-ai` que testa vagas demo e 3 vagas com tentativas reais de prompt injection, salvando o relatório em `data/eval_report.md`.

---

## Quick Start (Windows, Linux e macOS)

### 1. Instalador unificado (`scripts/setup.py`)

O instalador usa apenas biblioteca padrão, valida Python **3.11+**, cria `.venv`, instala dependências, copia `.env.example`, `profile.example.yaml` e `watchlist.example.yaml` (sem sobrescrever arquivos já existentes) e executa `cli.py init`:

**Windows (duplo clique ou terminal):**
```bat
scripts\setup_windows.bat
scripts\run_dashboard.bat
```
*(Ou `scripts\setup_windows.bat --dev --semantic` para incluir ferramentas de desenvolvimento / embeddings neurais.)*

**Linux / macOS:**
```bash
chmod +x scripts/*.sh
./scripts/setup.sh
./scripts/run_dashboard.sh
```
*(Flags opcionais: `--dev`, `--semantic`, `--check`, `--no-init`.)*

**Diagnóstico rápido de ambiente em qualquer OS:**
```bash
python scripts/setup.py --check
```

**Agendamento diário (08:30, nunca envia e-mails):**
- **Windows:** `scripts\schedule_daily_windows.bat`
- **Linux / macOS (cron):** `./scripts/schedule_daily_unix.sh` (`--remove` para remover; no macOS você também pode usar `launchd` apontando para `scripts/run_daily.sh`).

### 2. Docker

```bash
# Modo local persistindo dados em ./data (container não-root com HEALTHCHECK)
docker compose up --build

# Modo demonstração em memória (sem precisar de perfil ou OAuth)
DEMO_MODE=1 docker compose up --build
```

Acesse `http://localhost:8501`.

### 3. Demo interativa no Streamlit Community Cloud

Para publicar uma demonstração segura de portfólio sem credenciais reais:
1. Conecte o repositório no [Streamlit Community Cloud](https://share.streamlit.io/).
2. Aponte o arquivo principal para `app.py`.
3. Em **App settings → Secrets**, defina:
   ```toml
   DEMO_MODE = "1"
   ```
Nesse modo, cada sessão recebe um banco SQLite `:memory:` isolado, `GMAIL_MODE=simulation`, perfil fictício (`profile.example.yaml`) e dados populados automaticamente — nada é gravado em disco nem enviado para fora.

---

## Configuração, Modos de Envio e Limites

| `GMAIL_MODE` | Rascunhos | Envio |
|---|---|---|
| `simulation` (padrão) | simulados, locais | simulado, local |
| `drafts` | **reais** no seu Gmail | **bloqueado** |
| `live` | reais | **somente e-mails aprovados** |

- **Tetos rígidos:** **5 e-mails/dia e 20/semana (janela móvel de 7 dias)** — o `.env` só pode reduzir esses limites.
- **Trava de segurança:** contatos de demonstração e o `profile.example.yaml` **nunca** são enviados em modo `live`.
- **Currículo por área:** suporte a `RESUME_ATTACHMENT_PATH` (padrão) e `RESUME_ATTACHMENT_PATH_A/B/C/D`.
- **E-mail multipart:** envia texto plano + alternativa HTML escapada com links clicáveis.
- **Provedor de IA opcional (`AI_PROVIDER`):** `anthropic`, `openai_compat` (Ollama, OpenAI, Gemini) ou `none`.
- **Re-ranking semântico opcional (`SEMANTIC_BACKEND`):** `none`, `auto`, `tfidf`, `fastembed`, `sentence_transformers` ou `ollama`.
- Após editar o perfil, rode `python cli.py rescore` (ou salve pela aba **Configurações & Perfil → Perfil**, que recalcula automaticamente).

### Configurar a Gmail API (OAuth 2.0)

O sistema nunca solicita a senha do Gmail. O token fica em `secrets/token.json` (ignorado pelo Git).

1. Acesse [console.cloud.google.com](https://console.cloud.google.com) e crie um projeto.
2. Em *APIs e serviços → Biblioteca*, ative a **Gmail API**.
3. Na *Tela de consentimento OAuth*, escolha **Externo** e adicione seu e-mail como usuário de teste.
4. Em *Credenciais → Criar credenciais → ID do cliente OAuth* (**App para computador**), baixe o JSON como `secrets/client_secret.json`.
5. Defina `GMAIL_MODE=drafts` no `.env` e rode `python cli.py init` para autorizar.
6. Escopos usados: `gmail.compose` (rascunhos/envio) e `gmail.readonly` (detecção e classificação de respostas/bounces/OOO nas threads enviadas).

> Com o app em modo *Testing*, o token expira em **7 dias**. O diagnóstico `cli.py doctor` e a sidebar do dashboard avisam quando o token passa de 6 dias.

---

## CLI e Dashboard

### Comandos principais da CLI

```bash
python cli.py init                                  # inicializa banco e confere perfil
python cli.py doctor [--test-ai]                    # diagnóstico de saúde da configuração
python cli.py onboard --pdf Curriculo.pdf [--use-ai]# gera rascunho de profile.yaml + queries
python cli.py profile --pdf Curriculo.pdf           # matriz de cargos e conferência PDF x perfil
python cli.py fetch-jobs                            # busca nas fontes do watchlist.yaml
python cli.py import-url https://empresa/vaga/123   # importa vaga via JSON-LD / OpenGraph
python cli.py import-jobs data/vagas.csv            # importa CSV (UTF-8 ou Excel cp1252)
python cli.py add-job --title ... --company ...     # cadastra vaga colando descrição
python cli.py rescore                               # recalcula pontuações (+ re-ranking se ativo)
python cli.py rerank [--backend auto] [--weight 0.2]# re-ranking semântico local das vagas
python cli.py gaps [--min-score 70]                 # lacunas de mercado nas vagas salvas
python cli.py check-postings                        # verifica se URLs ainda estão abertas
python cli.py research --company X --website URL --scan-careers
python cli.py kit --opp 12                          # kit LinkedIn + formulário + ATS
python cli.py contacts-from-posting --opp 12        # extrai e-mails publicados na descrição
python cli.py add-contact --company X --email rh@x.com --source-url URL --attested
python cli.py prepare --contact 3 --opp 12          # gera e-mail + rascunho (aguarda aprovação)
python cli.py review                                # lista pendentes e cota
python cli.py approve 7                             # aprovação explícita (+ checagem MX fora de simulação)
python cli.py send 7                                # envia apenas se aprovado + limites + modo
python cli.py replies                               # classifica respostas (positive/negative/opt_out/auto_reply/bounce)
python cli.py followups                             # elegíveis após 7 dias úteis (com feriados nacionais BR)
python cli.py followup 7                            # prepara follow-up (também exige aprovação)
python cli.py eval-ai [--n 6]                       # testa IA + guardrails contra prompt injection
python cli.py daily                                 # rotina agendável (NUNCA envia e-mails)
python cli.py seed-demo / purge-demo                # carrega ou remove dados fictícios
python cli.py export --dir data/export              # exporta CSVs (cria diretório automaticamente)
```

### Páginas do Dashboard (`streamlit run app.py`)

- **Sidebar acessível:** controles de **Alto contraste** e **Texto ampliado**, foco por teclado (`:focus-visible`) e status de saúde textual (`[OK]` / `[AVISO]` / `[ERRO]`).
- **Painel:** KPIs, cota restante, ações pendentes, oportunidades prioritárias e **Quadro Kanban (CRM)** de 5 colunas.
- **Oportunidades:** importação por URL/CSV/texto, filtros com dicas (`help=`), alternância entre **score híbrido e determinístico**, seleção direta na tabela, pesquisa no site oficial da empresa, cadastro de contatos e **Kit de Candidatura**.
- **Contatos:** auditoria de procedência/evidência, lista de não contato e exclusão (LGPD).
- **Revisão de e-mails:** edição com **prévia ao vivo**, contagem de palavras, feedback imediato de guardrails, aprovação/envio, respostas/follow-ups e histórico selecionável.
- **Relatórios:** **funil de conversão**, **taxa de resposta por faixa de score**, breakdown por área/idioma/tipo, top empresas, **lacunas de mercado**, exportação em disco e **download de CSV direto no navegador**.
- **Configurações & Perfil:** Onboarding PDF, editor visual de skills (`data_editor`), editor YAML de perfil/fontes, ações rápidas (incluindo re-ranking semântico) e diagnóstico de saúde.

---

## Regras de contatos, LGPD e Pontuação

- **Procedência obrigatória:** e-mail só é aceito se estiver publicado em fonte legítima (anúncio da vaga ou página institucional) com URL registrada, ou atestado pelo usuário com URL. Padrões deduzidos (`nome.sobrenome@empresa.com`) são rejeitados.
- **Respeito a `robots.txt`:** toda leitura institucional passa pelo `PoliteFetcher` com intervalo entre requisições. Não há scraping de LinkedIn, Indeed ou APIs privadas.
- **Follow-ups e respostas:** máximo de 1 primeiro contato e 1 follow-up por contato (índice único no SQLite), considerando feriados nacionais brasileiros (`modules/holidays_br.py`). Respostas *Out-of-Office* (`auto_reply`) não cancelam follow-up; pedidos de `opt_out` vão automaticamente para a lista de supressão.
- **LGPD:** dados mínimos (data de nascimento nunca é extraída ou armazenada), exclusão completa pelo dashboard (`forget_contact`) mantendo apenas o endereço na tabela de supressão e redação automática de tokens/chaves nos logs.
- **Pontuação determinística (0–100):** Técnica 30% · Senioridade 20% · Experiências/projetos 15% · Acadêmica 10% · Transferência 10% · Inglês 5% · Crescimento 10%. Vagas pleno/sênior ficam limitadas a 54. Faixas: `85–100` excelente · `70–84` boa · `55–69` interessante com lacunas · `<55` baixa prioridade.

---

## Testes e Qualidade

```bash
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
mypy .
python -m pytest -q
```

O workflow de CI (`.github/workflows/ci.yml`) executa lint (`ruff`), checagem estática de tipos (`mypy`) e testes (`pytest`) em **Ubuntu, Windows e macOS** com **Python 3.11 e 3.13**. Todos os testes usam fixtures fictícias isoladas (`tests/fixtures/profile.yaml`), HTTP falso e `SimulatedGmail`.
