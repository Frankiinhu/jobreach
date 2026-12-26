"""Taxonomia de competências e análise determinística de texto de vagas.

Tudo aqui é regra explícita (sem IA): o mesmo texto sempre gera o mesmo resultado.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional


def normalize(text: Optional[str]) -> str:
    """minúsculas, sem acentos."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


# nome canônico -> padrões (aplicados ao texto normalizado)
SKILL_PATTERNS: dict[str, list[str]] = {
    "python": [r"\bpython\b"],
    "pandas": [r"\bpandas\b"],
    "numpy": [r"\bnumpy\b"],
    "scikit-learn": [r"scikit[- ]?learn", r"\bsklearn\b"],
    "machine learning": [r"machine learning", r"aprendizado de maquina"],
    "tensorflow": [r"\btensorflow\b"],
    "pytorch": [r"\bpytorch\b"],
    "sql": [r"\bsql\b"],
    "postgresql": [r"\bpostgres(?:ql)?\b"],
    "mysql": [r"\bmysql\b"],
    "sqlserver": [r"sql server", r"\bsqlserver\b"],
    "mongodb": [r"\bmongo(?:db)?\b"],
    "redis": [r"\bredis\b"],
    "couchdb": [r"\bcouchdb\b"],
    "supabase": [r"\bsupabase\b"],
    "bancos de dados": [r"bancos? de dados", r"\bdatabases?\b"],
    "react native": [r"react[ -]?native"],
    "react": [r"\breact(?:\.?js)?\b(?![ -]?native)"],
    "typescript": [r"\btypescript\b"],
    "javascript": [r"\bjavascript\b", r"\becmascript\b", r"\bjs\b"],
    "node": [r"\bnode(?:\.?js)?\b"],
    "expo": [r"\bexpo\b"],
    "mobile": [r"\bmobile\b", r"\bandroid\b", r"\bios\b", r"aplicativos? moveis"],
    "fastapi": [r"\bfastapi\b"],
    "django": [r"\bdjango\b"],
    "flask": [r"\bflask\b"],
    "apis rest": [r"\brest(?:ful)?\b", r"\bapis?\b", r"web ?services?"],
    "git": [r"\bgit\b", r"\bgithub\b", r"\bgitlab\b", r"\bbitbucket\b"],
    "docker": [r"\bdocker\b"],
    "kubernetes": [r"\bkubernetes\b", r"\bk8s\b"],
    "aws": [r"\baws\b", r"amazon web services"],
    "azure": [r"\bazure\b"],
    "gcp": [r"\bgcp\b", r"google cloud"],
    "linux": [r"\blinux\b"],
    "ci/cd": [r"ci ?/ ?cd", r"integracao continua", r"continuous integration", r"\bjenkins\b", r"github actions"],
    "power bi": [r"power ?bi"],
    "tableau": [r"\btableau\b"],
    "looker": [r"\blooker\b"],
    "excel": [r"\bexcel\b"],
    "etl": [r"\betl\b", r"\belt\b", r"pipelines? de dados", r"data pipelines?"],
    "airflow": [r"\bairflow\b"],
    "spark": [r"\bspark\b", r"\bpyspark\b"],
    "dbt": [r"\bdbt\b"],
    "databricks": [r"\bdatabricks\b"],
    "snowflake": [r"\bsnowflake\b"],
    "bigquery": [r"\bbigquery\b"],
    "plotly": [r"\bplotly\b"],
    "visualizacao de dados": [r"visualizacao de dados", r"data viz", r"\bdashboards?\b"],
    "analise de dados": [r"analise de dados", r"data analysis", r"\banalytics\b"],
    "estatistica": [r"\bestatistic\w*", r"\bstatistics\b"],
    "pdfplumber": [r"\bpdfplumber\b"],
    "java": [r"\bjava\b"],
    "c#": [r"c#", r"\.net\b", r"\bdotnet\b"],
    "php": [r"\bphp\b"],
    "kotlin": [r"\bkotlin\b"],
    "swift": [r"\bswift\b"],
    "flutter": [r"\bflutter\b"],
    "selenium": [r"\bselenium\b"],
    "cypress": [r"\bcypress\b"],
    "playwright": [r"\bplaywright\b"],
    "testes automatizados": [r"testes? automatizados?", r"test automation", r"automated tests?"],
    "postman": [r"\bpostman\b"],
    "jira": [r"\bjira\b"],
    "scrum": [r"\bscrum\b"],
    "kanban": [r"\bkanban\b"],
    "metodologias ageis": [r"metodologias? ageis", r"\bagile\b"],
    "automacao": [r"\bautoma\w*", r"\brpa\b", r"\bscripts?\b"],
    "integracao de sistemas": [r"integracao (?:de|entre) (?:sistemas|dados)", r"\bintegrations?\b"],
    "orientacao a objetos": [r"\bpoo\b", r"orientad[oa] a objetos", r"object[- ]oriented", r"\boop\b"],
    "algoritmos e estruturas de dados": [r"estruturas? de dados", r"\balgoritmos?\b", r"data structures"],
}

DISPLAY = {
    "python": "Python", "pandas": "Pandas", "numpy": "NumPy", "scikit-learn": "Scikit-Learn",
    "machine learning": "Machine Learning", "sql": "SQL", "postgresql": "PostgreSQL",
    "mongodb": "MongoDB", "couchdb": "CouchDB", "supabase": "Supabase", "redis": "Redis",
    "bancos de dados": "bancos de dados", "react native": "React Native", "react": "React",
    "typescript": "TypeScript", "javascript": "JavaScript", "expo": "Expo", "mobile": "desenvolvimento mobile",
    "fastapi": "FastAPI", "apis rest": "APIs REST", "git": "Git e GitHub", "aws": "AWS",
    "ci/cd": "CI/CD", "plotly": "Plotly", "visualizacao de dados": "visualização de dados",
    "analise de dados": "análise de dados", "pdfplumber": "PDFPlumber", "scrum": "Scrum",
    "kanban": "Kanban", "automacao": "automação de processos", "etl": "ETL",
    "integracao de sistemas": "integração de sistemas", "metodologias ageis": "metodologias ágeis",
    "algoritmos e estruturas de dados": "algoritmos e estruturas de dados",
    "orientacao a objetos": "orientação a objetos",
}

# ferramentas relativamente rápidas de aprender (usadas no critério de transferência)
TOOL_LIKE = {"power bi", "tableau", "looker", "excel", "jira", "postman", "docker", "git", "linux",
             "airflow", "dbt", "metodologias ageis", "scrum", "kanban", "bigquery", "snowflake"}

# competência exigida -> competências do perfil que tornam o aprendizado "adjacente"
ADJACENT: dict[str, list[str]] = {
    "power bi": ["pandas", "plotly", "sql", "visualizacao de dados"],
    "tableau": ["pandas", "plotly", "sql", "visualizacao de dados"],
    "looker": ["sql", "visualizacao de dados"],
    "excel": ["pandas", "analise de dados"],
    "airflow": ["python", "etl", "automacao"],
    "dbt": ["sql", "python"],
    "spark": ["python", "pandas", "sql"],
    "databricks": ["python", "pandas", "sql"],
    "snowflake": ["sql"], "bigquery": ["sql"],
    "etl": ["pandas", "automacao", "sql"],
    "django": ["fastapi", "python"], "flask": ["fastapi", "python"],
    "node": ["typescript", "javascript"], "react": ["react native", "typescript", "javascript"],
    "javascript": ["typescript"],
    "docker": ["git", "aws", "ci/cd"], "kubernetes": ["aws", "ci/cd"],
    "azure": ["aws"], "gcp": ["aws"], "linux": ["git"],
    "mysql": ["sql", "postgresql"], "sqlserver": ["sql"],
    "tensorflow": ["scikit-learn", "machine learning", "python"],
    "pytorch": ["scikit-learn", "machine learning", "python"],
    "selenium": ["python", "typescript"], "cypress": ["typescript", "javascript"],
    "playwright": ["typescript", "python"],
    "testes automatizados": ["python", "git", "apis rest"],
    "postman": ["apis rest"], "jira": ["scrum", "kanban"],
    "java": ["algoritmos e estruturas de dados", "orientacao a objetos"],
    "c#": ["algoritmos e estruturas de dados", "orientacao a objetos"],
    "php": ["algoritmos e estruturas de dados"],
    "kotlin": ["react native", "mobile"], "swift": ["react native", "mobile"],
    "flutter": ["react native", "mobile"],
    "estatistica": ["scikit-learn", "pandas"],
}

_COMPILED = {k: [re.compile(p) for p in v] for k, v in SKILL_PATTERNS.items()}
_NEGATION = re.compile(
    r"nao (?:e )?(?:necessari\w*|obrigatori\w*|exigid\w*|precisa)|sem necessidade|dispensavel|not required|no need|not necessary"
)
_PREFERRED = re.compile(
    r"\b(diferenciais?|desejaveis?|desejavel|nice to have|preferred|good to have|bonus points)\b"
)


def display_name(skill: str) -> str:
    return DISPLAY.get(skill, skill)


def _is_negated(text: str, pos: int) -> bool:
    start = max(0, pos - 40)
    prefix = text[start:pos]
    for sep in (".", ";", "\n"):
        idx = prefix.rfind(sep)
        if idx >= 0:
            prefix = prefix[idx + 1:]
    return bool(_NEGATION.search(prefix))


def extract_skills(text: Optional[str]) -> set[str]:
    t = normalize(text)
    found: set[str] = set()
    for name, pats in _COMPILED.items():
        if any(not _is_negated(t, m.start()) for p in pats for m in p.finditer(t)):
            found.add(name)
    return found


def job_skill_sets(title: str, description: str) -> tuple[set[str], set[str]]:
    """(obrigatórias, desejáveis). Tudo após 'diferenciais/desejável/nice to have' é desejável."""
    nd = normalize(description or "")
    m = _PREFERRED.search(nd)
    cut = m.start() if m else len(nd)
    required = extract_skills(f"{title}\n{nd[:cut]}")
    preferred = extract_skills(nd[cut:]) - required
    return required, preferred


# ----------------------------------------------------------------- idioma
_PT = {"de", "para", "com", "em", "uma", "voce", "vaga", "experiencia", "conhecimento", "nossa", "equipe", "que", "dos", "das", "ou"}
_EN = {"the", "and", "for", "with", "you", "our", "team", "will", "experience", "of", "to", "in", "is", "are", "we"}


def detect_language(text: str) -> str:
    words = re.findall(r"[a-z]+", normalize(text))
    pt = sum(1 for w in words if w in _PT)
    en = sum(1 for w in words if w in _EN)
    return "en" if en > pt else "pt"


# ------------------------------------------------------------- senioridade
def detect_seniority(title: str, text: str = "") -> tuple[str, Optional[int]]:
    """Retorna (rótulo, anos de experiência exigidos, se houver)."""
    t = normalize(title)
    body = normalize(text)
    years = None
    for m in re.finditer(
        r"(\d{1,2})\s*\+?\s*(?:anos?|years?)[^.\n]{0,60}?experi|experi[^.\n]{0,60}?(\d{1,2})\s*\+?\s*(?:anos?|years?)",
        body,
    ):
        n = int(m.group(1) or m.group(2))
        years = n if years is None else max(years, n)

    if re.search(r"\b(estagi\w*|intern|internship)\b", t):
        return "estágio", years
    if re.search(r"\btrainee\b", t):
        return "trainee", years
    if re.search(r"\b(senior|sr|lead|staff|principal|especialista|specialist|head|gerente|manager|coordenador|arquiteto|architect)\b", t):
        return "sênior", years
    if re.search(r"\b(pleno|mid|middle|pl)\b", t):
        return "pleno", years
    if re.search(r"\b(junior|jr|entry[ -]level|early career)\b", t):
        return "júnior", years
    head = body[:500]
    if re.search(r"\b(estagi\w*|internship)\b", head):
        return "estágio", years
    if re.search(r"\bjunior\b|\bjr\b", head):
        return "júnior", years
    if years is not None:
        if years >= 5:
            return "sênior", years
        if years >= 3:
            return "pleno", years
        return "júnior", years
    return "desconhecido", years


# ------------------------------------------------------------------- áreas
AREA_LABELS = {
    "A": "Análise e Engenharia de Dados",
    "B": "Desenvolvimento de Software",
    "C": "QA e Qualidade de Software",
    "D": "IA e Machine Learning",
    "X": "Fora das áreas-alvo",
}
_AREA_RULES = [
    ("C", r"\bqa\b|quality assurance|qualidade de software|\btester\b|testes? de software|analista de testes|software test"),
    ("D", r"machine learning|inteligencia artificial|\bia\b|\bai\b|data scien|ciencia de dados|cientista de dados|\bml\b"),
    ("A", r"\bdados\b|\bdata\b|analytics|\bbi\b|business intelligence|\betl\b"),
    ("B", r"desenvolv|developer|software|backend|back-end|frontend|front-end|full ?stack|mobile|react|programador|engenheiro de software|python"),
]


def classify_area(title: str, text: str = "") -> str:
    t = normalize(title)
    for code, pat in _AREA_RULES:
        if re.search(pat, t):
            return code
    body = normalize(text)[:1500]
    best, best_hits = "X", 1  # exige pelo menos 2 ocorrências para classificar pela descrição
    for code, pat in _AREA_RULES:
        hits = len(re.findall(pat, body))
        if hits > best_hits:
            best, best_hits = code, hits
    return best


def detect_modality(text: str) -> str:
    t = normalize(text)
    if re.search(r"hibrid|hybrid", t):
        return "híbrida"
    if re.search(r"\bremot[oa]\b|home ?office|teletrabalho|work from home|\bremote\b", t):
        return "remota"
    if re.search(r"presencial|on-?site|in-?office", t):
        return "presencial"
    return "desconhecida"
