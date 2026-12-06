"""M6 Knowledge Base & M6i Ingestion: persistent cards, chunking, BM25 + dense hybrid search (RRF)."""

from __future__ import annotations

import logging
import math
import os
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ideon_schemas import EvidenceItem, IdeaCard
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .db import (
    Base,
    CardRow,
    CardSourceRow,
    IngestionRunRow,
    NicheRow,
    default_data_dir,
    make_engine,
    normalize_url,
    resolve_database_url,
)
from .embeddings import Embedder, get_embedder, tokenize
from .index import LocalNumpyIndex, VectorIndex, build_index
from .rerank import Candidate, Reranker, build_reranker

log = logging.getLogger("kb.store")

MAX_CHUNKS_PER_CARD = 12
CANDIDATES = 60  # per-retriever candidate depth before fusion
RRF_K = 60.0
RERANK_DEPTH = 30  # fused candidates handed to the reranker
MAX_CHUNKS_PER_CARD_RESULT = 2
FRESH_DAYS = int(os.getenv("KB_FRESH_DAYS", "30"))
_UNSET: Any = object()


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


def _tokenize(text_: str) -> list[str]:
    return tokenize(text_)


def _chunk_text(text_: str, chunk_size: int = 280, overlap: int = 40) -> list[str]:
    clean = " ".join(text_.split())
    if len(clean) <= chunk_size:
        return [clean] if clean else []
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        if end < len(clean) and clean[end] != " ":  # never cut inside a word
            space = clean.rfind(" ", start + chunk_size // 2, end)
            end = space if space > start else end
        chunks.append(clean[start:end].strip())
        if end >= len(clean):
            break
        start = max(start + 1, end - overlap)
        if start > 0 and clean[start - 1] != " ":  # the next chunk starts at a word boundary too
            nxt = clean.find(" ", start, end)
            start = nxt + 1 if nxt != -1 else start
    return chunks


def card_document(card: IdeaCard) -> str:
    """Searchable text of a card; skips fields already contained in the free text."""
    parts = [card.name.strip(), card.summary.strip(), card.problem.strip(), card.text.strip()]
    out: list[str] = []
    for part in parts:
        if part and not any(part in prev for prev in out):
            out.append(part.rstrip("."))
    return ". ".join(out)


def date_ord(value: str) -> int:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value or "")
    return int("".join(m.groups())) if m else 0


def _to_row(card: IdeaCard, norm: str, run_id: str) -> CardRow:
    return CardRow(
        id=card.id,
        norm_url=norm,
        name=card.name,
        summary=card.summary,
        problem=card.problem,
        customer=card.customer,
        niche_tags=list(card.niche_tags),
        stage=card.stage,
        funding_usd=card.funding_usd,
        source=card.source,
        url=card.url,
        published_at=card.published_at,
        fetched_at=card.fetched_at,
        text=card.text,
        run_id=run_id,
    )


def _to_card(row: CardRow) -> IdeaCard:
    return IdeaCard(
        id=row.id,
        name=row.name,
        summary=row.summary,
        problem=row.problem or "",
        customer=row.customer or "",
        niche_tags=list(row.niche_tags or []),
        stage=row.stage or "unknown",
        funding_usd=row.funding_usd,
        source=row.source,
        url=row.url,
        published_at=row.published_at or "",
        fetched_at=row.fetched_at or "",
        text=row.text,
    )


class KnowledgeBaseStore:
    """SQL-backed card store with BM25 + dense (Qdrant or persisted numpy) hybrid retrieval."""

    def __init__(
        self,
        database_url: str | None = None,
        data_dir: Path | None = None,
        embedder: Embedder | None = None,
        index: VectorIndex | None = None,
        reranker: Reranker | None = _UNSET,
    ) -> None:
        self.database_url = resolve_database_url(database_url, data_dir)
        in_memory = self.database_url in {"sqlite://", "sqlite:///:memory:"}
        self.data_dir: Path | None = None if in_memory else (data_dir or default_data_dir())
        self._embedder = embedder
        self.engine = make_engine(self.database_url)
        Base.metadata.create_all(self.engine)
        if index is not None:
            self.index = index
        elif in_memory:
            self.index = LocalNumpyIndex(None)
        else:
            self.index = build_index(self.data_dir)
        self.reranker: Reranker | None = build_reranker() if reranker is _UNSET else reranker
        self._lock = threading.RLock()
        self._index_ready = False
        self.niches_dirty = False

        self.cards: dict[str, IdeaCard] = {}
        self.card_niche: dict[str, str | None] = {}
        self._norm_to_id: dict[str, str] = {}
        self._source_keys: set[tuple[str, str, str]] = set()
        self.chunks: list[ChunkRecord] = []
        self._chunk_pos: dict[str, int] = {}
        self._postings: dict[str, dict[int, int]] = defaultdict(dict)
        self._doclen: list[int] = []
        self._load()

    # ------------------------------------------------------------------ loading
    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = get_embedder()
        return self._embedder

    def _load(self) -> None:
        with Session(self.engine) as s:
            for row in s.scalars(select(CardRow).order_by(CardRow.ingested_at, CardRow.id)):
                card = _to_card(row)
                self.cards[card.id] = card
                self.card_niche[card.id] = row.niche
                self._norm_to_id[row.norm_url] = card.id
                self._add_chunks(card)
            for cid, src, norm in s.execute(
                select(CardSourceRow.card_id, CardSourceRow.source, CardSourceRow.norm_url)
            ):
                self._source_keys.add((cid, src, norm))

    def _add_chunks(self, card: IdeaCard) -> list[ChunkRecord]:
        new: list[ChunkRecord] = []
        for idx, piece in enumerate(_chunk_text(card_document(card))[:MAX_CHUNKS_PER_CARD]):
            toks = _tokenize(piece)
            rec = ChunkRecord(
                evidence_id=f"{card.id}#c{idx}",
                card_id=card.id,
                quote=piece,
                source=card.source,
                url=card.url,
                niche_tags=card.niche_tags,
                published_at=card.published_at,
                fetched_at=card.fetched_at,
                tokens=toks,
            )
            pos = len(self.chunks)
            self.chunks.append(rec)
            self._chunk_pos[rec.evidence_id] = pos
            self._doclen.append(len(toks))
            for term, tf in Counter(toks).items():
                self._postings[term][pos] = tf
            new.append(rec)
        return new

    @staticmethod
    def _payload(rec: ChunkRecord) -> dict[str, Any]:
        return {"source": rec.source, "date_ord": date_ord(rec.published_at), "card_id": rec.card_id}

    def _ensure_index(self) -> None:
        """Reconcile the vector index with the chunks stored in SQL (idempotent, restart-safe)."""
        if self._index_ready:
            return
        emb = self.embedder
        if self.index.embedder_name() != emb.name:
            log.info("(re)building vector index with %s", emb.name)
            self.index.reset(emb.name, emb.dim)
            existing: set[str] = set()
        else:
            existing = self.index.ids()
        wanted = {c.evidence_id for c in self.chunks}
        stale = [i for i in existing if i not in wanted and not i.startswith("__")]
        if stale:
            self.index.delete(stale)
        self._embed_into_index([c for c in self.chunks if c.evidence_id not in existing])
        self.index.flush()
        self._index_ready = True

    def _embed_into_index(self, recs: list[ChunkRecord]) -> None:
        for start in range(0, len(recs), 256):
            batch = recs[start : start + 256]
            vecs = self.embedder.embed_documents([r.quote for r in batch])
            self.index.upsert([r.evidence_id for r in batch], vecs, [self._payload(r) for r in batch])

    # ------------------------------------------------------------------ ingest
    def ingest_cards(self, cards: list[IdeaCard], run_id: str = "manual") -> dict[str, int]:
        with self._lock:
            self._ensure_index()
            added = 0
            dropped = 0
            added_by_source: Counter[str] = Counter()
            new_chunks: list[ChunkRecord] = []
            with Session(self.engine) as s:
                for card in cards:
                    norm = normalize_url(card.url)
                    canonical = card.id if card.id in self.cards else self._norm_to_id.get(norm)
                    if canonical is not None:
                        dropped += 1
                        key = (canonical, card.source, norm)
                        if key not in self._source_keys:
                            s.add(
                                CardSourceRow(
                                    card_id=canonical,
                                    source=card.source,
                                    url=card.url,
                                    norm_url=norm,
                                    run_id=run_id,
                                )
                            )
                            self._source_keys.add(key)
                        continue
                    s.add(_to_row(card, norm, run_id))
                    s.flush()
                    s.add(
                        CardSourceRow(
                            card_id=card.id, source=card.source, url=card.url, norm_url=norm, run_id=run_id
                        )
                    )
                    self._source_keys.add((card.id, card.source, norm))
                    self.cards[card.id] = card
                    self.card_niche[card.id] = None
                    self._norm_to_id[norm] = card.id
                    new_chunks.extend(self._add_chunks(card))
                    added += 1
                    added_by_source[card.source] += 1
                s.add(
                    IngestionRunRow(
                        run_id=run_id,
                        added=added,
                        dropped=dropped,
                        total_cards=len(self.cards),
                        by_source=dict(added_by_source),
                    )
                )
                s.commit()
            self._embed_into_index(new_chunks)
            self.index.flush()
            if added:
                self.niches_dirty = True
            return {
                "added": added,
                "dropped": dropped,
                "total_cards": len(self.cards),
                "total_chunks": len(self.chunks),
            }

    # ------------------------------------------------------------------ search
    def _matches(self, ch: ChunkRecord, source: str | None, niche: str | None, date_from: str | None) -> bool:
        if source and ch.source != source:
            return False
        if niche:
            n = niche.lower()
            in_tags = n in [t.lower() for t in ch.niche_tags]
            if not in_tags and (self.card_niche.get(ch.card_id) or "").lower() != n:
                return False
        return not (date_from and ch.published_at and ch.published_at < date_from)

    def _bm25(self, q_tokens: list[str], allowed: set[int] | None, limit: int) -> list[tuple[int, float]]:
        n_docs = len(self.chunks)
        if n_docs == 0:
            return []
        avgdl = (sum(self._doclen) / n_docs) or 1.0
        k1, b = 1.5, 0.75
        scores: dict[int, float] = defaultdict(float)
        for term in set(q_tokens):
            posting = self._postings.get(term)
            if not posting:
                continue
            idf = math.log(1.0 + (n_docs - len(posting) + 0.5) / (len(posting) + 0.5))
            for pos, tf in posting.items():
                if allowed is not None and pos not in allowed:
                    continue
                dl = self._doclen[pos]
                scores[pos] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / avgdl))
        return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:limit]

    def search(
        self,
        query: str,
        top_k: int = 8,
        source: str | None = None,
        niche: str | None = None,
        date_from: str | None = None,
    ) -> list[EvidenceItem]:
        q_tokens = _tokenize(query)
        with self._lock:
            if not q_tokens or not self.chunks:
                return []
            self._ensure_index()
            allowed: set[int] | None = None
            if source or niche or date_from:
                allowed = {
                    i for i, ch in enumerate(self.chunks) if self._matches(ch, source, niche, date_from)
                }
                if not allowed:
                    return []

            bm25 = self._bm25(q_tokens, allowed, CANDIDATES)
            allowed_ids = {self.chunks[i].evidence_id for i in allowed} if (niche and allowed) else None
            dense = self.index.search(
                self.embedder.embed_query(query),
                CANDIDATES,
                source=source,
                date_ord_from=date_ord(date_from or "") or None,
                allowed=allowed_ids,
            )

            rrf: dict[int, float] = {}
            for rank, (pos, _) in enumerate(bm25):
                rrf[pos] = rrf.get(pos, 0.0) + 1.0 / (RRF_K + rank + 1)
            for rank, (eid, _) in enumerate(dense):
                pos = self._chunk_pos.get(eid, -1)
                if pos >= 0:
                    rrf[pos] = rrf.get(pos, 0.0) + 1.0 / (RRF_K + rank + 1)

            fused = sorted(rrf.items(), key=lambda x: x[1], reverse=True)
            if self.reranker is not None:
                pool = fused[: max(RERANK_DEPTH, top_k)]
                cands = [
                    Candidate(
                        quote=self.chunks[pos].quote,
                        card_name=self.cards[self.chunks[pos].card_id].name,
                        fused_score=score,
                    )
                    for pos, score in pool
                ]
                scores = self.reranker.score(query, cands)
                fused = sorted(
                    ((pos, sc) for (pos, _), sc in zip(pool, scores, strict=True)),
                    key=lambda x: x[1],
                    reverse=True,
                )
            ranked: list[tuple[int, float]] = []
            per_card: Counter[str] = Counter()
            for pos, score in fused:
                cid = self.chunks[pos].card_id
                if per_card[cid] >= MAX_CHUNKS_PER_CARD_RESULT:
                    continue
                per_card[cid] += 1
                ranked.append((pos, score))
                if len(ranked) >= top_k:
                    break
            return [self._evidence(pos, score) for pos, score in ranked]

    def _evidence(self, pos: int, score: float) -> EvidenceItem:
        ch = self.chunks[pos]
        return EvidenceItem(
            evidence_id=ch.evidence_id,
            card_id=ch.card_id,
            quote=ch.quote,
            source=ch.source,
            url=ch.url,
            score=round(score, 5),
        )

    # ------------------------------------------------------------------ misc
    def ping(self) -> bool:
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True

    def stats(self) -> dict[str, Any]:
        by_source: dict[str, int] = {}
        fresh_cutoff = (datetime.now(UTC) - timedelta(days=FRESH_DAYS)).date().isoformat()
        fresh = 0
        for card in self.cards.values():
            by_source[card.source] = by_source.get(card.source, 0) + 1
            if card.fetched_at and card.fetched_at[:10] >= fresh_cutoff:
                fresh += 1
        with Session(self.engine) as s:
            runs = int(s.scalar(select(func.count()).select_from(IngestionRunRow)) or 0)
            last = s.scalar(select(func.max(IngestionRunRow.started_at)))
            niches = int(s.scalar(select(func.count()).select_from(NicheRow)) or 0)
        if niches == 0:
            niches = len({t.lower() for c in self.cards.values() for t in c.niche_tags})
        total = len(self.cards)
        return {
            "total_cards": total,
            "total_chunks": len(self.chunks),
            "by_source": by_source,
            "ingestion_runs": runs,
            "freshness_ratio": round(fresh / total, 4) if total else 0.0,
            "freshness_days": FRESH_DAYS,
            "niches_covered": niches,
            "last_ingest_at": last.isoformat() if last else None,
            "vector_backend": self.index.backend,
            "embedder": self.embedder.name if self._embedder is not None else "uninitialised",
            "reranker": self.reranker.name if self.reranker is not None else "off",
            "db_backend": self.engine.dialect.name,
        }
