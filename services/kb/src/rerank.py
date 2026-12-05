"""Second-stage reranking applied after RRF fusion.

``KB_RERANK`` selects the strategy: ``lexical`` (default, offline score-fusion), ``cross-encoder``
(fastembed ms-marco cross-encoder, falls back to lexical if the model cannot be loaded), ``auto``
(cross-encoder when loadable) or ``off``.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Protocol

from .embeddings import tokenize

log = logging.getLogger("kb.rerank")

CROSS_ENCODER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


@dataclass
class Candidate:
    quote: str
    card_name: str
    fused_score: float  # RRF score from BM25 + dense fusion


class Reranker(Protocol):
    name: str

    def score(self, query: str, candidates: list[Candidate]) -> list[float]: ...


def _bigrams(tokens: list[str]) -> set[tuple[str, str]]:
    return set(zip(tokens, tokens[1:], strict=False))


class LexicalReranker:
    """Score-fusion rerank: RRF position + query-term coverage + phrase/bigram overlap + title match."""

    name = "lexical-fusion"

    def score(self, query: str, candidates: list[Candidate]) -> list[float]:
        if not candidates:
            return []
        q_tokens = tokenize(query)
        q_set = set(q_tokens)
        q_bi = _bigrams(q_tokens)
        q_lower = " ".join(query.lower().split())
        top = max(c.fused_score for c in candidates) or 1.0
        out: list[float] = []
        for c in candidates:
            toks = tokenize(c.quote)
            tset = set(toks)
            coverage = len(q_set & tset) / len(q_set) if q_set else 0.0
            bigram = len(q_bi & _bigrams(toks)) / len(q_bi) if q_bi else 0.0
            title = len(q_set & set(tokenize(c.card_name))) / len(q_set) if q_set else 0.0
            phrase = 1.0 if q_lower and q_lower in " ".join(c.quote.lower().split()) else 0.0
            out.append(
                0.45 * (c.fused_score / top) + 0.30 * coverage + 0.10 * bigram + 0.10 * title + 0.05 * phrase
            )
        return out


class CrossEncoderReranker:
    """Cross-encoder relevance scores via fastembed; raises on construction if unavailable."""

    def __init__(self, model_name: str = CROSS_ENCODER_MODEL) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(model_name=model_name)
        self.name = f"cross-encoder:{model_name}"

    def score(self, query: str, candidates: list[Candidate]) -> list[float]:
        if not candidates:
            return []
        raw = [float(x) for x in self._model.rerank(query, [c.quote for c in candidates])]
        lo, hi = min(raw), max(raw)
        span = (hi - lo) or 1.0
        top = max(c.fused_score for c in candidates) or 1.0
        # blend normalised cross-encoder score with the fused retrieval score to stay robust
        return [
            0.8 * ((r - lo) / span) + 0.2 * (c.fused_score / top)
            for r, c in zip(raw, candidates, strict=True)
        ]


def build_reranker(mode: str | None = None) -> Reranker | None:
    chosen = (mode or os.getenv("KB_RERANK") or "lexical").lower()
    if chosen in {"off", "none", ""}:
        return None
    if chosen in {"cross-encoder", "auto"}:
        try:
            return CrossEncoderReranker(os.getenv("KB_RERANK_MODEL", CROSS_ENCODER_MODEL))
        except Exception as exc:
            log.warning("cross-encoder unavailable (%s); using lexical rerank", exc)
    return LexicalReranker()
