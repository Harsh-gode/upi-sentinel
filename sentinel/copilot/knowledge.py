"""Retrieval-augmented generation (RAG) over the fraud playbooks.

1. Chunk: each markdown playbook is split by `##` section, so a retrieved chunk is
   one self-contained piece of guidance ("Immediate actions", "Common false positives").
2. Embed: 384-dim vectors. By default a hashed bag of word + character n-grams
   (fast, offline, deterministic). Set EMBEDDINGS_MODEL=sentence-transformers/all-MiniLM-L6-v2
   (and `pip install sentence-transformers`) for neural semantic embeddings of the
   same size - the stores do not change.
3. Store + search: PostgreSQL + pgvector (cosine distance `<=>`) when available,
   otherwise an in-memory NumPy index. Same interface either way.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer
from sklearn.pipeline import FeatureUnion
from sqlalchemy import text

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
DIM = 384


@dataclass
class Chunk:
    id: str
    doc: str
    title: str
    section: str
    text: str

    def as_source(self, score: float | None = None) -> dict:
        out = {"id": self.id, "doc": self.doc, "title": self.title, "section": self.section}
        if score is not None:
            out["score"] = round(float(score), 4)
        return out


def load_chunks(directory: Path = KNOWLEDGE_DIR) -> list[Chunk]:
    chunks = []
    for path in sorted(directory.glob("*.md")):
        raw = path.read_text()
        title = re.search(r"^#\s+(.+)$", raw, re.M).group(1).strip()
        parts = re.split(r"^##\s+", raw, flags=re.M)
        for i, part in enumerate(parts[1:], start=1):
            section, _, body = part.partition("\n")
            body = body.strip()
            if body:
                chunks.append(Chunk(id=f"{path.stem}#{i}", doc=path.stem, title=title,
                                    section=section.strip(), text=f"{title} - {section.strip()}\n{body}"))
    return chunks


# ------------------------------------------------------------------ embeddings
class HashingEmbedder:
    """Offline embedding: hashed word uni/bi-grams + character 3-5-grams, L2-normalised."""

    name = "hashing-384"

    def __init__(self, dim: int = DIM):
        self.vec = FeatureUnion([
            ("w", HashingVectorizer(n_features=dim, ngram_range=(1, 2), alternate_sign=False, norm=None,
                                    stop_words="english")),
            ("c", HashingVectorizer(n_features=dim, analyzer="char_wb", ngram_range=(3, 5),
                                    alternate_sign=False, norm=None)),
        ])
        self.dim = dim

    def embed(self, texts: list[str]) -> np.ndarray:
        m = self.vec.transform([t.lower() for t in texts]).toarray()
        m = m[:, : self.dim] + 0.5 * m[:, self.dim:]  # fold the two hashed spaces into one 384-dim vector
        m = np.log1p(m)
        norms = np.linalg.norm(m, axis=1, keepdims=True)
        return (m / np.where(norms == 0, 1, norms)).astype(np.float32)


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.model = SentenceTransformer(model_name)
        self.name = model_name
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)


def get_embedder():
    model = os.getenv("EMBEDDINGS_MODEL")
    if model:
        try:
            emb = SentenceTransformerEmbedder(model)
            if emb.dim == DIM:
                return emb
        except Exception:
            pass
    return HashingEmbedder()


# ------------------------------------------------------------------ stores
class MemoryStore:
    backend = "memory"

    def __init__(self):
        self.chunks: list[Chunk] = []
        self.matrix = np.zeros((0, DIM), dtype=np.float32)

    def index(self, chunks: list[Chunk], vectors: np.ndarray):
        self.chunks, self.matrix = chunks, vectors

    def search(self, qvec: np.ndarray, k: int) -> list[tuple[Chunk, float]]:
        sims = self.matrix @ qvec
        top = np.argsort(-sims)[:k]
        return [(self.chunks[i], float(sims[i])) for i in top]


class PgVectorStore:
    backend = "pgvector"

    def __init__(self, engine):
        self.engine = engine
        with engine.begin() as conn:
            conn.exec_driver_sql(f"""
                CREATE TABLE IF NOT EXISTS kb_chunks (
                    id TEXT PRIMARY KEY, doc TEXT, title TEXT, section TEXT, text TEXT,
                    embedding vector({DIM}))""")

    @staticmethod
    def _lit(v: np.ndarray) -> str:
        return "[" + ",".join(f"{x:.6f}" for x in v) + "]"

    def index(self, chunks: list[Chunk], vectors: np.ndarray):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("TRUNCATE kb_chunks")
            conn.execute(text("""INSERT INTO kb_chunks (id, doc, title, section, text, embedding)
                                 VALUES (:id, :doc, :title, :section, :text, CAST(:emb AS vector))"""),
                         [{**c.__dict__, "emb": self._lit(v)} for c, v in zip(chunks, vectors, strict=True)])

    def search(self, qvec: np.ndarray, k: int) -> list[tuple[Chunk, float]]:
        with self.engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, doc, title, section, text, 1 - (embedding <=> CAST(:q AS vector)) AS sim
                FROM kb_chunks ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"""),
                {"q": self._lit(qvec), "k": k}).all()
        return [(Chunk(r.id, r.doc, r.title, r.section, r.text), float(r.sim)) for r in rows]


class KnowledgeBase:
    def __init__(self, engine=None, use_pgvector: bool = False):
        self.embedder = get_embedder()
        self.chunks = load_chunks()
        self.store = PgVectorStore(engine) if (engine is not None and use_pgvector) else MemoryStore()
        self.store.index(self.chunks, self.embedder.embed([c.text for c in self.chunks]))

    @property
    def info(self) -> dict:
        return {"chunks": len(self.chunks), "embeddings": self.embedder.name, "vector_store": self.store.backend}

    def search(self, query: str, k: int = 4) -> list[dict]:
        qvec = self.embedder.embed([query])[0]
        return [{**c.as_source(score), "text": c.text} for c, score in self.store.search(qvec, k)]
