# ADR-001: Hybrid search (BM25 + dense, RRF fusion) with a lexical reranker for the knowledge base (M6)

- **Status**: Accepted
- **Context**: Evidence retrieval must find exact product names and tool identifiers as well as paraphrased ideas.
  Dense vectors alone are weak on exact names; keyword search alone is weak on paraphrase.
- **Options**: (1) dense vector search only, (2) BM25 keyword search only, (3) BM25 + dense fused with Reciprocal Rank
  Fusion, then a second-stage reranker.
- **Decision**: Option 3. `services/kb/src/store.py` fuses BM25 and dense candidates with RRF (k = 60); the top 30 go
  to a reranker. Default reranker is lexical score fusion (query-term coverage, phrase/bigram overlap, title match);
  a cross-encoder is optional (`KB_RERANK=cross-encoder`) and was **not measured**. The dense side is Qdrant when
  `QDRANT_URL` is reachable, otherwise a persisted numpy index.
- **Measured** (`eval/results/retrieval_baseline.json`, snapshot `data/snapshots/cards.jsonl`, 2,740 cards,
  30 queries in `eval/retrieval/queries.json`, hashed bag-of-words embedder `hashed-bow-256` + BM25 + lexical rerank):
  **Recall@5 = 0.90, MRR@5 = 0.8111**. Three queries missed. This is a regression gate:
  `eval/retrieval/test_snapshot_retrieval.py` fails if Recall@5 drops below 0.88.
- **Not measured**: the vector-only and BM25-only ablations (so this ADR does **not** claim an improvement over them);
  real sentence embeddings (`fastembed`, BAAI/bge-small-en-v1.5 could not be downloaded in the build environment);
  the cross-encoder reranker; per-query latency; Postgres full-text search (the KB stores cards in SQLite by default and
  accepts a SQL URL via `KB_DATABASE_URL`; only SQLite + Qdrant were exercised, see `docs/known-limits.md`).
- **Cost**: two retrieval paths to maintain and an extra service (Qdrant) in the compose/Kubernetes stacks.
- **AI use**: drafted by an AI coding assistant; the metric values above are copied from the generated results file,
  not from memory.
