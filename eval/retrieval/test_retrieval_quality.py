"""Fast toy-corpus retrieval gate: Recall@5 >= 0.80 on 20 hand-written queries (20-card corpus)."""

from __future__ import annotations

import json
from pathlib import Path

from ideon_schemas import IdeaCard

from services.kb.src.embeddings import HashedEmbedder
from services.kb.src.store import KnowledgeBaseStore

CORPUS = [
    ("card_r01", "KubePolicy", "Kubernetes NetworkPolicy visualizer and egress debugger", ["kubernetes"]),
    ("card_r02", "SoloReview", "Async code review bot for solo developer PRs", ["devtools"]),
    ("card_r03", "FastCSV", "Streaming CSV export replacing slow pandas memory spikes", ["data"]),
    ("card_r04", "FreelanceTax", "Invoice automation and quarterly tax tracker for freelancers", ["fintech"]),
    ("card_r05", "LoRAStudio", "Local LLM fine tuning with LoRA and QLoRA on free GPUs", ["ai"]),
    ("card_r06", "A11yCheck", "Accessibility audit runner using Chrome DevTools protocol", ["web"]),
    ("card_r07", "PgExplain", "Postgres query plan analyzer and missing index advisor", ["database"]),
    ("card_r08", "StudyLoop", "Student study planner with spaced repetition flashcards", ["edtech"]),
    ("card_r09", "FlakeCatch", "GitHub Actions flaky test detector and retry analyzer", ["ci"]),
    ("card_r10", "PromptShield", "Prompt injection firewall and guardrail for RAG agents", ["security"]),
    ("card_r11", "ImageScan", "Docker image vulnerability scanner wrapper around Trivy", ["security"]),
    (
        "card_r12",
        "PodNotes",
        "Podcast transcript summarizer exporting to Obsidian markdown",
        ["productivity"],
    ),
    ("card_r13", "ChurnPulse", "Micro SaaS churn analytics connected to Stripe webhooks", ["saas"]),
    ("card_r14", "FastLimiter", "FastAPI rate limiter middleware backed by Redis", ["backend"]),
    ("card_r15", "SpecDiff", "OpenAPI schema diff tool catching breaking API changes", ["api"]),
    ("card_r16", "CVTailor", "Resume bullet tailor matching job description keywords", ["career"]),
    ("card_r17", "TfDrift", "Terraform drift detection with instant Slack alerts", ["infra"]),
    ("card_r18", "TubeChapters", "YouTube chapter generator creating accurate timestamps", ["media"]),
    ("card_r19", "HybridRAG", "RAG hybrid search combining BM25, dense vectors, and reranking", ["ai"]),
    ("card_r20", "JenkinsWatch", "Jenkins pipeline log anomaly detector for failing builds", ["ci"]),
]


def test_retrieval_recall_at_5_gate() -> None:
    store = KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder())
    cards = [
        IdeaCard(
            id=cid,
            name=name,
            summary=desc,
            niche_tags=tags,
            source="github",
            url=f"https://example.com/{cid}",
            text=f"{name}. {desc}",
        )
        for cid, name, desc, tags in CORPUS
    ]
    store.ingest_cards(cards)

    queries_path = Path(__file__).resolve().parent / "toy_queries.json"
    queries = json.loads(queries_path.read_text(encoding="utf-8"))
    assert len(queries) >= 20

    hits = 0
    for item in queries:
        results = store.search(item["query"], top_k=5)
        returned_ids = {r.card_id for r in results}
        if item["expected_card_id"] in returned_ids:
            hits += 1

    recall_at_5 = hits / len(queries)
    assert recall_at_5 >= 0.80, f"Recall@5 dropped to {recall_at_5:.2f} (< 0.80 baseline)"
