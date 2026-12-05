"""Embedding backends: fastembed (real sentence embeddings) with a hashed bag-of-words fallback."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from typing import Protocol

import numpy as np

log = logging.getLogger("kb.embeddings")

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]{2,}", text.lower())


class Embedder(Protocol):
    name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class HashedEmbedder:
    """Deterministic bag-of-words hashing embedding (no model download, offline, CI-friendly)."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self.name = f"hashed-bow-{dim}"

    def _one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        toks = tokenize(text)
        for tok in toks:
            idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.dim
            vec[idx] += 1.0
        for a, b in zip(toks, toks[1:], strict=False):
            idx = int(hashlib.md5(f"{a} {b}".encode()).hexdigest(), 16) % self.dim
            vec[idx] += 0.5
        norm = math.sqrt(float(np.dot(vec, vec)))
        return vec / norm if norm > 0 else vec

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.stack([self._one(t) for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._one(text)


class FastEmbedder:
    """Real embeddings via fastembed (ONNX, CPU). Raises on construction if the model is unavailable."""

    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model_name)
        self.name = f"fastembed:{model_name}"
        probe = next(iter(self._model.embed(["dimension probe"])))
        self.dim = int(probe.shape[0])
        self._bge = "bge" in model_name.lower()

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        arr = np.stack([np.asarray(v, dtype=np.float32) for v in self._model.embed(texts, batch_size=64)])
        return _l2(arr)

    def embed_query(self, text: str) -> np.ndarray:
        q = _QUERY_PREFIX + text if self._bge else text
        vec = np.asarray(next(iter(self._model.embed([q]))), dtype=np.float32)
        out: np.ndarray = _l2(vec[None, :])[0]
        return out


def _l2(arr: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    out: np.ndarray = (arr / norms).astype(np.float32)
    return out


_cached: Embedder | None = None


def get_embedder(force_reload: bool = False) -> Embedder:
    """KB_EMBEDDER=auto|fastembed|hashed (default auto: fastembed if importable and loadable)."""
    global _cached
    if _cached is not None and not force_reload:
        return _cached
    mode = os.getenv("KB_EMBEDDER", "auto").lower()
    model = os.getenv("KB_EMBED_MODEL", DEFAULT_MODEL)
    emb: Embedder
    if mode == "hashed":
        emb = HashedEmbedder()
    else:
        try:
            emb = FastEmbedder(model)
        except Exception as exc:
            if mode == "fastembed":
                raise
            log.warning("fastembed unavailable (%s); falling back to hashed embeddings", exc)
            emb = HashedEmbedder()
    _cached = emb
    return emb
