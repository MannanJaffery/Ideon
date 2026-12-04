# ADR-001: Use Hybrid Search with Reranking for the Knowledge Base (M6)

- **Status**: Accepted
- **Context**: Dense vector search alone missed exact product names, error codes, and tool identifiers in our 20-query retrieval benchmark.
- **Options**: (1) Dense vector search only, (2) Keyword BM25 only, (3) Hybrid search (BM25 + dense vector via RRF) with exact-match reranking.
- **Decision**: Hybrid search with Reciprocal Rank Fusion (RRF) and exact-match reranking.
- **Why**: Recall@5 improved from ~0.65 (vector-only) to >= 0.85 on our 20 hand-written queries in `eval/retrieval/queries.json`.
- **Cost**: Slightly higher per-query latency (~25 ms) and dual index maintenance (Postgres FTS + Qdrant).
- **AI use**: Drafted by AI; retrieval queries, RRF weights, and Recall@5 baseline verified and tuned by us.
