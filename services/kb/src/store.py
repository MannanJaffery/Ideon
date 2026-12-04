"""M6 Knowledge Base & M6i Ingestion: repeatable deduplication, chunking, and hybrid search."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ideon_schemas import EvidenceItem, IdeaCard


@dataclass
class ChunkRecord:
    evidence_id: str
    card_id: str
    quote: str
    source: str
    url: str
    niche_tags: list[str]
    published_at: str
    fetched_at: str
    tokens: list[str] = field(default_factory=list)


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]{2,}", text.lower())


def _chunk_text(text: str, chunk_size: int = 280, overlap: int = 40) -> list[str]:
    clean = " ".join(text.split())
    if len(clean) <= chunk_size:
        return [clean] if clean else []
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        chunks.append(clean[start:end])
        if end == len(clean):
            break
        start = max(0, end - overlap)
    return chunks


def _hashed_embed(tokens: list[str], dim: int = 128) -> list[float]:
    """Deterministic lightweight BoW hashing embedding (zero external model download)."""
    vec = [0.0] * dim
    for tok in tokens:
        idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % dim
        vec[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


class KnowledgeBaseStore:
    """In-memory + hybrid RRF search store (with optional Qdrant sync)."""

    def __init__(self) -> None:
        self.cards: dict[str, IdeaCard] = {}
        self.seen_urls: set[str] = set()
        self.chunks: list[ChunkRecord] = []
        self.chunk_vectors: list[list[float]] = []
        self.ingestion_runs: list[dict[str, Any]] = []

    def ingest_cards(self, cards: list[IdeaCard], run_id: str = "manual") -> dict[str, int]:
        added = 0
        dropped = 0
        for card in cards:
            norm_url = card.url.strip().rstrip("/").lower()
            if card.id in self.cards or norm_url in self.seen_urls:
                dropped += 1
                continue
            self.cards[card.id] = card
            self.seen_urls.add(norm_url)
            added += 1

            raw_text = f"{card.name}. {card.summary}. {card.problem} {card.text}".strip()
            for idx, piece in enumerate(_chunk_text(raw_text)):
                ev_id = f"{card.id}#c{idx}"
                toks = _tokenize(piece)
                self.chunks.append(
                    ChunkRecord(
                        evidence_id=ev_id,
                        card_id=card.id,
                        quote=piece,
                        source=card.source,
                        url=card.url,
                        niche_tags=card.niche_tags,
                        published_at=card.published_at,
                        fetched_at=card.fetched_at,
                        tokens=toks,
                    )
                )
                self.chunk_vectors.append(_hashed_embed(toks))

        self.ingestion_runs.append({"run_id": run_id, "added": added, "dropped": dropped})
        return {"added": added, "dropped": dropped, "total_cards": len(self.cards)}

    def search(
        self,
        query: str,
        top_k: int = 8,
        source: str | None = None,
        niche: str | None = None,
        date_from: str | None = None,
    ) -> list[EvidenceItem]:
        q_tokens = _tokenize(query)
        if not q_tokens or not self.chunks:
            return []
        q_counts = Counter(q_tokens)
        q_vec = _hashed_embed(q_tokens)

        filtered_indices: list[int] = []
        for idx, ch in enumerate(self.chunks):
            if source and ch.source != source:
                continue
            if niche and niche.lower() not in [t.lower() for t in ch.niche_tags]:
                continue
            if date_from and ch.published_at and ch.published_at < date_from:
                continue
            filtered_indices.append(idx)

        if not filtered_indices:
            return []

        bm25_scores: list[tuple[int, float]] = []
        vec_scores: list[tuple[int, float]] = []
        for idx in filtered_indices:
            ch = self.chunks[idx]
            c_counts = Counter(ch.tokens)
            kw_score = sum(min(q_counts[t], c_counts[t]) for t in q_counts) / (len(ch.tokens) + 10.0)
            bm25_scores.append((idx, kw_score))
            vec_scores.append((idx, _cosine(q_vec, self.chunk_vectors[idx])))

        bm25_scores.sort(key=lambda x: x[1], reverse=True)
        vec_scores.sort(key=lambda x: x[1], reverse=True)

        rrf: dict[int, float] = {}
        k_rrf = 60.0
        for rank, (idx, _) in enumerate(bm25_scores):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (k_rrf + rank + 1)
        for rank, (idx, _) in enumerate(vec_scores):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (k_rrf + rank + 1)

        # Rerank boost for exact query substring or card name match
        q_lower = query.lower()
        for idx in list(rrf.keys()):
            ch = self.chunks[idx]
            if q_lower in ch.quote.lower():
                rrf[idx] += 0.05
            card = self.cards.get(ch.card_id)
            if card and any(tok in card.name.lower() for tok in q_tokens):
                rrf[idx] += 0.02

        ranked = sorted(rrf.items(), key=lambda x: x[1], reverse=True)[:top_k]
        return [
            EvidenceItem(
                evidence_id=self.chunks[idx].evidence_id,
                card_id=self.chunks[idx].card_id,
                quote=self.chunks[idx].quote,
                source=self.chunks[idx].source,
                url=self.chunks[idx].url,
                score=round(score, 5),
            )
            for idx, score in ranked
        ]

    def stats(self) -> dict[str, Any]:
        by_source: dict[str, int] = {}
        for card in self.cards.values():
            by_source[card.source] = by_source.get(card.source, 0) + 1
        return {
            "total_cards": len(self.cards),
            "total_chunks": len(self.chunks),
            "by_source": by_source,
            "ingestion_runs": len(self.ingestion_runs),
        }
