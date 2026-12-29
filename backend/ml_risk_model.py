"""
Lightweight ML severity assistant for Predictive Code Assistant.

Trains a TF-IDF + Logistic Regression classifier from imported dataset records
that explicitly contain a severity label. It deliberately ignores generic
0/1 labels (for example, code-search relevance labels) because those are not
bug-risk labels.

The classifier is an auxiliary severity estimator for already-detected
candidate findings; it is not a standalone bug detector and its scores are
not calibrated probabilities of a bug occurring.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

_MODEL_CACHE = None
_MODEL_STATUS: dict[str, Any] | None = None
_MODEL_DB_MTIME: int | None = None

BASE_DIR = Path(__file__).resolve().parent
DATASET_DB = BASE_DIR / "database" / "code_datasets.db"
SEVERITY_MAP = {
    "critical": "critical",
    "high": "high",
    "medium": "medium",
    "moderate": "medium",
    "low": "low",
}


def _metadata_snippet(metadata: dict[str, Any]) -> str:
    values: list[str] = []
    for key in ("title", "description", "issue", "impact", "suggested_fix", "recommendation"):
        value = metadata.get(key)
        if isinstance(value, str):
            values.append(value)

    files = metadata.get("files")
    if isinstance(files, str):
        values.append(files)
    elif isinstance(files, dict):
        for value in files.values():
            if isinstance(value, str):
                values.append(value)
            elif isinstance(value, dict):
                for nested in value.values():
                    if isinstance(nested, str):
                        values.append(nested)

    for key in ("snippet", "code", "source", "example"):
        value = metadata.get(key)
        if isinstance(value, str):
            values.append(value)

    return "\n".join(values).strip()


def _load_training_rows() -> tuple[list[str], list[str]]:
    if not DATASET_DB.is_file():
        return [], []

    texts: list[str] = []
    labels: list[str] = []
    connection = sqlite3.connect(DATASET_DB, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute("""
            SELECT dataset_name, language, severity, description, code, metadata_json
            FROM code_examples
            WHERE LOWER(COALESCE(severity, '')) IN
                  ('critical', 'high', 'medium', 'moderate', 'low')
            ORDER BY id
        """).fetchall()

        for row in rows:
            label = SEVERITY_MAP.get(str(row["severity"] or "").lower())
            if not label:
                continue

            metadata: dict[str, Any] = {}
            try:
                parsed = json.loads(row["metadata_json"] or "{}")
                if isinstance(parsed, dict):
                    metadata = parsed
            except (TypeError, ValueError):
                metadata = {}

            snippet = str(row["code"] or "").strip() or _metadata_snippet(metadata)
            description = str(row["description"] or "").strip()
            text = "\n".join(part for part in (
                f"Language: {row['language'] or ''}",
                description,
                snippet,
            ) if part)

            if len(text.strip()) < 20:
                continue

            texts.append(text[:12000])
            labels.append(label)
    finally:
        connection.close()

    return texts, labels


def get_risk_model() -> tuple[Any | None, dict[str, Any]]:
    """Return a lazily trained severity classifier and honest availability metadata."""
    global _MODEL_CACHE, _MODEL_STATUS, _MODEL_DB_MTIME
    try:
        current_mtime = DATASET_DB.stat().st_mtime_ns if DATASET_DB.is_file() else None
    except OSError:
        current_mtime = None
    if _MODEL_STATUS is not None and current_mtime == _MODEL_DB_MTIME:
        return _MODEL_CACHE, dict(_MODEL_STATUS)

    _MODEL_DB_MTIME = current_mtime
    texts, labels = _load_training_rows()
    counts = {label: labels.count(label) for label in sorted(set(labels))}
    if len(texts) < 30 or len(counts) < 2 or min(counts.values(), default=0) < 5:
        _MODEL_CACHE = None
        _MODEL_STATUS = {
            "available": False,
            "name": "TF-IDF + Logistic Regression severity classifier",
            "training_examples": len(texts),
            "class_counts": counts,
            "reason": "Not enough severity-labelled examples. Static analysis remains active.",
        }
        return None, dict(_MODEL_STATUS)

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline

        model = Pipeline([
            ("tfidf", TfidfVectorizer(
                analyzer="char",
                ngram_range=(2, 5),
                min_df=1,
                max_features=60000,
                sublinear_tf=True,
            )),
            ("classifier", LogisticRegression(
                max_iter=1200,
                class_weight="balanced",
                random_state=42,
            )),
        ])
        model.fit(texts, labels)
        _MODEL_CACHE = model
        _MODEL_STATUS = {
            "available": True,
            "name": "TF-IDF + Logistic Regression",
            "training_examples": len(texts),
            "class_counts": counts,
            "training_source": "severity-labelled records in the local Dataset Manager database",
            "role": "auxiliary severity classification for static-analysis findings",
            "warning": "Not a calibrated probability of a bug; validate on a held-out labelled benchmark before making accuracy claims.",
        }
    except Exception as exc:
        _MODEL_CACHE = None
        _MODEL_STATUS = {
            "available": False,
            "name": "TF-IDF + Logistic Regression",
            "training_examples": len(texts),
            "class_counts": counts,
            "reason": f"ML dependencies or training unavailable: {type(exc).__name__}. Static analysis remains active.",
        }

    return _MODEL_CACHE, dict(_MODEL_STATUS)


def predict_severity(text: str) -> dict[str, Any] | None:
    model, status = get_risk_model()
    if model is None or not text.strip():
        return None

    try:
        probabilities = model.predict_proba([text[:12000]])[0]
        classes = list(model.classes_)
        ranked = sorted(
            [
                {"severity": str(label), "score": round(float(prob) * 100, 1)}
                for label, prob in zip(classes, probabilities)
            ],
            key=lambda item: item["score"],
            reverse=True,
        )
        return {
            "predicted_severity": ranked[0]["severity"],
            "confidence": ranked[0]["score"],
            "class_scores": ranked,
            "model": status["name"],
        }
    except Exception:
        return None
