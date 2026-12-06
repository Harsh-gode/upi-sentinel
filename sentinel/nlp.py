"""NLP: scam-wording classifier for UPI payment notes.

Collect-request scams are the hardest pattern for the behavioural model: the
victim pays from their own phone, in their own city, at a normal hour. But the
scammer has to give the victim a *reason* to approve the request, and that
reason often ends up in the payment note ("KYC update charges", "lottery prize
tax", "refund processing fee").

Model: TF-IDF over word 1-2-grams + character 3-5-grams (robust to typos,
casing and Hinglish), then logistic regression. Its output, `note_risk`, is
one feature of the main fraud model.
"""

from __future__ import annotations

from functools import lru_cache

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_score, recall_score
from sklearn.pipeline import FeatureUnion, Pipeline

from .config import NOTE_MODEL_PATH


def normalise(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def build_pipeline() -> Pipeline:
    features = FeatureUnion([
        ("words", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
        ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, sublinear_tf=True)),
    ])
    return Pipeline([
        ("tfidf", features),
        ("clf", LogisticRegression(max_iter=2000, C=1.0)),
    ])


class NoteClassifier:
    """Fraud probability of a payment note. Empty notes score 0."""

    def __init__(self, pipeline: Pipeline | None = None):
        self.pipeline = pipeline or build_pipeline()
        self._cached = lru_cache(maxsize=50_000)(self._score_one)

    def fit(self, notes, labels) -> NoteClassifier:
        notes = [normalise(n) for n in notes]
        self.pipeline.fit(notes, labels)
        self._cached.cache_clear()
        return self

    def predict_proba(self, notes) -> np.ndarray:
        notes = [normalise(n) for n in notes]
        out = np.zeros(len(notes))
        idx = [i for i, n in enumerate(notes) if n]
        if idx:
            out[idx] = self.pipeline.predict_proba([notes[i] for i in idx])[:, 1]
        return out

    def _score_one(self, note: str) -> float:
        return float(self.predict_proba([note])[0])

    def __call__(self, note: str) -> float:
        """Score a single note (cached: real notes repeat a lot)."""
        note = normalise(note)
        return self._cached(note) if note else 0.0

    def top_terms(self, k: int = 15) -> list[tuple[str, float]]:
        names = self.pipeline.named_steps["tfidf"].get_feature_names_out()
        coefs = self.pipeline.named_steps["clf"].coef_[0]
        words = [(n.split("__", 1)[1], c) for n, c in zip(names, coefs, strict=True) if n.startswith("words__")]
        return [(w, round(float(c), 3)) for w, c in sorted(words, key=lambda x: -x[1])[:k]]

    def save(self, path=NOTE_MODEL_PATH):
        joblib.dump(self.pipeline, path)

    @classmethod
    def load(cls, path=NOTE_MODEL_PATH) -> NoteClassifier:
        return cls(joblib.load(path))


def evaluate(model: NoteClassifier, notes, labels, threshold: float = 0.5) -> dict:
    labels = np.asarray(labels)
    mask = np.array([bool(normalise(n)) for n in notes])
    p = model.predict_proba(np.asarray(notes, dtype=object)[mask])
    y = labels[mask]
    pred = (p >= threshold).astype(int)
    return {
        "notes_scored": int(mask.sum()),
        "fraud_notes": int(y.sum()),
        "pr_auc": round(float(average_precision_score(y, p)), 4) if y.sum() else None,
        "precision": round(float(precision_score(y, pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y, pred, zero_division=0)), 4),
    }
