"""Esquema SQLite e constantes de domínio."""

CRM_STATUSES = [
    "Oportunidade identificada",
    "Em análise",
    "Contato identificado",
    "E-mail preparado",
    "Aguardando aprovação",
    "Candidatura via portal",
    "E-mail enviado",
    "Resposta recebida",
    "Processo seletivo iniciado",
    "Follow-up pendente",
    "Sem retorno",
    "Encerrado",
]

EMAIL_STATUSES = ["aguardando_aprovacao", "aprovado", "enviado", "descartado", "falhou"]
PENDING_EMAIL_STATUSES = ("aguardando_aprovacao", "aprovado")
EMAIL_KINDS = ["vaga", "espontanea", "encaminhamento", "followup"]
FIRST_CONTACT_KINDS = ("vaga", "espontanea", "encaminhamento")

# e-mails só podem ser usados quando têm uma destas procedências
SENDABLE_EMAIL_STATUSES = ("verificado_publicado", "atestado_usuario")

TABLES = {"companies", "opportunities", "contacts", "emails", "events", "suppression"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_key TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  website TEXT, careers_url TEXT, domain TEXT, notes TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dedupe_key TEXT UNIQUE NOT NULL,
  url TEXT,
  title TEXT NOT NULL,
  company TEXT NOT NULL,
  company_key TEXT NOT NULL,
  location TEXT, modality TEXT, seniority TEXT, area TEXT, salary_text TEXT,
  description TEXT, language TEXT,
  requirements_json TEXT, matched_json TEXT, missing_json TEXT,
  score REAL, score_breakdown_json TEXT, score_label TEXT, justification TEXT,
  passes_filters INTEGER NOT NULL DEFAULT 1, filter_reason TEXT,
  source TEXT, found_at TEXT NOT NULL, posting_status TEXT,
  crm_status TEXT NOT NULL DEFAULT 'Oportunidade identificada',
  last_interaction_at TEXT, next_action TEXT,
  is_demo INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_opp_url ON opportunities(url) WHERE url IS NOT NULL AND url != '';

CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_key TEXT NOT NULL, company TEXT NOT NULL,
  opportunity_id INTEGER REFERENCES opportunities(id) ON DELETE SET NULL,
  name TEXT, role TEXT,
  email TEXT,
  email_status TEXT NOT NULL DEFAULT 'indisponivel',
  source_type TEXT, source_url TEXT, evidence_snippet TEXT, verified_at TEXT,
  profile_url TEXT,
  warnings TEXT,
  do_not_contact INTEGER NOT NULL DEFAULT 0, dnc_reason TEXT,
  created_at TEXT NOT NULL,
  is_demo INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_contact_email ON contacts(email) WHERE email IS NOT NULL;

CREATE TABLE IF NOT EXISTS emails (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
  opportunity_id INTEGER REFERENCES opportunities(id) ON DELETE SET NULL,
  parent_email_id INTEGER REFERENCES emails(id) ON DELETE SET NULL,
  kind TEXT NOT NULL, language TEXT NOT NULL,
  subject TEXT NOT NULL, body TEXT NOT NULL, attachment_path TEXT,
  status TEXT NOT NULL,
  gmail_draft_id TEXT, gmail_message_id TEXT, gmail_thread_id TEXT,
  created_at TEXT NOT NULL, approved_at TEXT, sent_at TEXT,
  simulated INTEGER NOT NULL DEFAULT 1,
  reply_detected INTEGER NOT NULL DEFAULT 0, reply_snippet TEXT,
  warnings TEXT
);
-- no máximo UM primeiro contato e UM follow-up (não descartados) por contato
CREATE UNIQUE INDEX IF NOT EXISTS ux_first_contact ON emails(contact_id)
  WHERE kind IN ('vaga','espontanea','encaminhamento') AND status != 'descartado';
CREATE UNIQUE INDEX IF NOT EXISTS ux_followup ON emails(contact_id)
  WHERE kind = 'followup' AND status != 'descartado';

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, entity TEXT NOT NULL, entity_id INTEGER,
  type TEXT NOT NULL, detail TEXT
);

CREATE TABLE IF NOT EXISTS suppression (
  email TEXT PRIMARY KEY, reason TEXT, added_at TEXT NOT NULL
);
"""
