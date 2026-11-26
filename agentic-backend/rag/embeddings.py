"""Sentence-Transformers embeddings (local, no API cost), loaded once per process."""
from __future__ import annotations

import logging
import threading

import numpy as np

from config import settings

log = logging.getLogger("forge.embeddings")
_models: dict[str, object] = {}
_lock = threading.Lock()


def get_model(name: str | None = None):
    name = name or settings.embedding_model
    with _lock:
        if name not in _models:
            from sentence_transformers import SentenceTransformer

            log.info("Loading embedding model %s", name)
            _models[name] = SentenceTransformer(name, device="cpu")
        return _models[name]


def embed(texts: list[str], model_name: str | None = None, batch_size: int = 32) -> np.ndarray:
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)
    model = get_model(model_name)
    with _lock:  # sentence-transformers is not guaranteed thread-safe on CPU
        vecs = model.encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
    return np.asarray(vecs, dtype=np.float32)


def cosine_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Cosine similarity of already L2-normalised vectors."""
    return a @ b.T
