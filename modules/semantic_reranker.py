"""Re-ranking semântico opcional via embeddings locais (complementa o score determinístico)."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Callable, Optional, Protocol, Sequence

from database.db import Database
from modules.job_matcher import SENIORITY_CAP
from modules.profile import Profile
from modules.skill_extractor import normalize
from modules.utils import clamp_float, demo_clause

SEMANTIC_BACKENDS = ("none", "auto", "fastembed", "sentence_transformers", "ollama", "tfidf")

_TOKEN_RE = re.compile(r"[a-z0-9+#]{2,}")
_STOPWORDS = {
    "de", "do", "da", "dos", "das", "em", "no", "na", "nos", "nas", "para", "por", "com",
    "sem", "que", "uma", "uns", "umas", "como", "mais", "menos", "sobre", "entre", "voce",
    "nossa", "nosso", "seus", "suas", "the", "and", "for", "with", "from", "that", "this",
    "you", "our", "your", "will", "are", "have", "has", "not", "all", "can", "who",
}


class Embedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def profile_to_text(profile: Profile) -> str:
    """Serializa apenas fatos confirmados do perfil (nunca inclui skills não confirmadas)."""
    parts: list[str] = []
    summary = str(profile.data.get("summary") or "").strip()
    if summary:
        parts.append(summary)

    edu = profile.education
    edu_line = " ".join(str(edu.get(k) or "").strip() for k in ("degree", "institution")).strip()
    if edu_line:
        parts.append(edu_line)

    for exp in profile.data.get("experience") or []:
        if not isinstance(exp, dict):
            continue
        header = " ".join(str(exp.get(k) or "").strip() for k in ("role", "company")).strip()
        acts = " ".join(str(a).strip() for a in (exp.get("activities") or []) if a)
        if header or acts:
            parts.append(f"{header} {acts}".strip())

    for proj in profile.projects:
        name = str(proj.get("name") or "").strip()
        desc = str(proj.get("description") or "").strip()
        tags = " ".join(str(t).strip() for t in (proj.get("tags") or []) if t)
        block = " ".join(x for x in (name, desc, tags) if x)
        if block:
            parts.append(block)

    confirmed_skills = sorted(n for n, s in profile.skills.items() if s.confirmed)
    if confirmed_skills:
        parts.append("Competências: " + ", ".join(confirmed_skills))

    return "\n".join(parts)


def job_to_text(opp: dict[str, Any]) -> str:
    title = str(opp.get("title") or "").strip()
    desc = str(opp.get("description") or "")[:4000].strip()
    return f"{title}\n{desc}".strip()


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def similarity_to_score(sim: float) -> float:
    clipped = max(0.0, min(1.0, float(sim)))
    return round(clipped * 100.0, 1)


def combine_scores(det_score: float, sem_score: float, weight: float, seniority: str = "") -> float:
    w = clamp_float(weight, 0.20, 0.0, 0.40)
    combined = round((1.0 - w) * float(det_score) + w * float(sem_score), 1)
    if seniority in ("pleno", "sênior") and float(det_score) <= SENIORITY_CAP:
        return min(combined, float(SENIORITY_CAP))
    return combined


def _tokenize_ngrams(text: str) -> list[str]:
    norm = normalize(text)
    toks = [t for t in _TOKEN_RE.findall(norm) if t not in _STOPWORDS]
    bigrams = [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
    return toks + bigrams


class TfidfLocalEmbedder:
    """Embedder TF-IDF local (unigramas + bigramas, sublinear TF, smooth IDF, L2) 100% stdlib."""

    name = "tfidf"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        docs = [_tokenize_ngrams(t) for t in texts]
        n_docs = len(docs)
        if n_docs == 0:
            return []

        df: Counter[str] = Counter()
        for tokens in docs:
            df.update(set(tokens))

        vocab = sorted(df)
        idx = {term: i for i, term in enumerate(vocab)}
        idf = {term: math.log((1.0 + n_docs) / (1.0 + freq)) + 1.0 for term, freq in df.items()}

        vectors: list[list[float]] = []
        for tokens in docs:
            tf = Counter(tokens)
            vec = [0.0] * len(vocab)
            for term, count in tf.items():
                vec[idx[term]] = (1.0 + math.log(count)) * idf[term]
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0.0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors


class FastEmbedEmbedder:
    """Wrapper lazy para fastembed (ONNX local, sem PyTorch)."""

    name = "fastembed"

    def __init__(self, model_name: str = "intfloat/multilingual-e5-small"):
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:
            raise ImportError(
                "Pacote 'fastembed' não instalado. Instale com: pip install -r requirements-semantic.txt"
            ) from exc
        self.model_name = model_name
        self._model = TextEmbedding(model_name=model_name)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(x) for x in vec] for vec in self._model.embed(list(texts))]


class SentenceTransformersEmbedder:
    """Wrapper lazy para sentence-transformers (local)."""

    name = "sentence_transformers"

    def __init__(self, model_name: str = "paraphrase-multilingual-MiniLM-L12-v2"):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise ImportError(
                "Pacote 'sentence-transformers' não instalado. Instale com: pip install sentence-transformers"
            ) from exc
        self.model_name = model_name
        self._model = SentenceTransformer(model_name)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        arr = self._model.encode(list(texts), normalize_embeddings=True)
        return [[float(x) for x in row] for row in arr]


class OllamaEmbedder:
    """Cliente HTTP para endpoint local de embeddings do Ollama (`/api/embed`)."""

    name = "ollama"

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model_name: str = "nomic-embed-text",
        http_post: Optional[Callable[..., Any]] = None,
        timeout: int = 30,
    ):
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self._http_post = http_post
        self.timeout = timeout

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        url = f"{self.base_url}/api/embed"
        payload = {"model": self.model_name, "input": list(texts)}
        if self._http_post is not None:
            data = self._http_post(url, json=payload, timeout=self.timeout)
        else:
            import requests

            resp = requests.post(url, json=payload, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
        raw_vecs = data.get("embeddings") or []
        return [[float(x) for x in vec] for vec in raw_vecs]


def build_embedder(settings: Any, backend_override: Optional[str] = None) -> Optional[Embedder]:
    backend = (backend_override or getattr(settings, "semantic_backend", "none") or "none").strip().lower()
    model = getattr(settings, "semantic_model", None) or None
    base_url = getattr(settings, "semantic_base_url", "http://localhost:11434")

    if backend == "none":
        return None
    if backend == "tfidf":
        return TfidfLocalEmbedder()
    if backend == "fastembed":
        return FastEmbedEmbedder(model_name=model or "intfloat/multilingual-e5-small")
    if backend == "sentence_transformers":
        return SentenceTransformersEmbedder(model_name=model or "paraphrase-multilingual-MiniLM-L12-v2")
    if backend == "ollama":
        return OllamaEmbedder(base_url=base_url, model_name=model or "nomic-embed-text")
    if backend == "auto":
        for factory in (
            lambda: FastEmbedEmbedder(model_name=model or "intfloat/multilingual-e5-small"),
            lambda: SentenceTransformersEmbedder(model_name=model or "paraphrase-multilingual-MiniLM-L12-v2"),
        ):
            try:
                return factory()
            except ImportError:
                continue
        return TfidfLocalEmbedder()
    raise ValueError(f"backend semântico inválido: {backend!r} (opções: {', '.join(SEMANTIC_BACKENDS)})")


def rerank_list(
    profile: Profile,
    opps: Sequence[dict[str, Any]],
    embedder: Embedder,
    weight: float = 0.20,
) -> list[dict[str, Any]]:
    if not opps:
        return []
    w = clamp_float(weight, 0.20, 0.0, 0.40)
    p_text = profile_to_text(profile)
    j_texts = [job_to_text(o) for o in opps]
    vectors = embedder.embed([p_text, *j_texts])
    p_vec = vectors[0]
    results: list[dict[str, Any]] = []
    for opp, j_vec in zip(opps, vectors[1:], strict=True):
        sem = similarity_to_score(cosine_similarity(p_vec, j_vec))
        det = float(opp.get("score") or 0.0)
        comb = combine_scores(det, sem, w, str(opp.get("seniority") or ""))
        results.append({**opp, "semantic_score": sem, "combined_score": comb})
    results.sort(key=lambda r: float(r.get("combined_score") or 0.0), reverse=True)
    return results


def rerank_opportunities(
    db: Database,
    profile: Profile,
    embedder: Embedder,
    weight: float = 0.20,
    include_demo: bool = True,
) -> dict[str, Any]:
    w = clamp_float(weight, 0.20, 0.0, 0.40)
    clause = demo_clause(include_demo, where=True)
    rows = db.query(f"SELECT id, title, description, score, seniority FROM opportunities{clause}")
    if not rows:
        return {"atualizadas": 0, "backend": embedder.name, "peso": w, "media_semantica": 0.0}
    ranked = rerank_list(profile, rows, embedder, weight=w)
    for r in ranked:
        db.update(
            "opportunities",
            int(r["id"]),
            {"semantic_score": r["semantic_score"], "combined_score": r["combined_score"]},
        )
    avg_sem = round(sum(float(r["semantic_score"]) for r in ranked) / len(ranked), 1)
    return {"atualizadas": len(ranked), "backend": embedder.name, "peso": w, "media_semantica": avg_sem}
