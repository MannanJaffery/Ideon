"""M7 Niche & Trend Analyst: real clustering of cards into niches, trends and gaps.

Pipeline: TF-IDF -> truncated SVD (LSA embedding) -> KMeans (k picked by silhouette around a size-driven
target) -> niches named from the dominant tag / top centroid terms -> monthly mention series -> least-squares
slope -> rising / flat / saturated by relative slope and size -> gap list from complaint-style text with
evidence ids. Results are persisted in ``niches`` / ``niche_stats`` and ``cards.niche``.
"""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import numpy as np
from ideon_schemas import IdeaCard
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .db import CardRow, NicheRow, NicheStatRow, utcnow
from .store import card_document

if TYPE_CHECKING:
    from .store import KnowledgeBaseStore

log = logging.getLogger("kb.analyst")

GENERIC_TAGS = set(
    """hackernews showhn askhn github reddit yc startup launch producthunt sideproject hn general launched
    product app tool github-issue news active inactive acquired public unknown prototype""".split()
)
BATCH_CODE = re.compile(r"[a-z]\d{2}")  # YC batch codes such as s26 / w25
GENERIC_TERMS = set(
    """show ask hn http https com www app tool tools build built building using use used new like just want
    make made open source github repo project simple easy free best get one can also need help way time people
    org io co ycombinator producthunt reddit launch launched product company companies yc startup users user
    platform software based work working works support supports provides allows api data code stars topics
    problem comments comment pain points top description team status active inactive francisco san news
    hacker hackernews askhn showhn years year version issues issue feature title list hello hi going really
    thing things lot got ve don doesn didn isn ll re html github-issue commenters say winter summer spring
    fall york london usa inc ltd llc start think know good feel day long lean faster inspired did love try run
    written better great lots many much makes making wanted upvotes sure tell doing feedback started
    features questions area currently solution multiple curious lately november december today
    tried modern media labs world digital online smart global tech technology service services""".split()
)
COMPLAINT_CUES = re.compile(
    r"\b(annoying|frustrat\w*|painful|pain point|hate|wish|struggl\w*|tedious|too slow|slow|broken|"
    r"can'?t|cannot|no good|missing|lack\w*|why is there no|looking for|need a|there'?s no|terrible|"
    r"nightmare|headache|hard to|difficult|waste|manual\w*|expensive|unreliable|buggy)\b",
    re.IGNORECASE,
)
BOILERPLATE = re.compile(
    r"https?://\S+|\d[\d,.]*\s*(points?|stars?|upvotes?|comments?|open issues?)[^.|]*|"
    r"YC (winter|summer|spring|fall) \d{4}|Y Combinator company|team of \d+|"
    r"based in [^;.]+|status \w+|language \w+|Topics:|on Hacker News|"
    r"Commenters say:|Project:|Issue in \S+ with \d+ comments|Open issues:",
    re.IGNORECASE,
)
MIN_CARDS_TO_CLUSTER = 12
WINDOW_MONTHS = 12


def _month_of(card: IdeaCard) -> str:
    for value in (card.published_at, card.fetched_at):
        if value and re.match(r"\d{4}-\d{2}", value):
            return value[:7]
    return datetime.now(UTC).strftime("%Y-%m")


def _month_range(first: str, last: str) -> list[str]:
    y, m = int(first[:4]), int(first[5:7])
    ly, lm = int(last[:4]), int(last[5:7])
    out: list[str] = []
    while (y, m) <= (ly, lm):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def _target_k(n: int) -> int:
    return max(3, min(40, round(n / 40)))


def _cluster_text(card: IdeaCard) -> str:
    """Topical text for clustering: card text minus source boilerplate (stats, urls, templates)."""
    tags = [t for t in card.niche_tags if t.lower() not in GENERIC_TAGS]
    return BOILERPLATE.sub(" ", card_document(card)) + " " + " ".join(tags)


def cluster_cards(cards: list[IdeaCard]) -> tuple[list[int], Any, list[str]]:
    """Return (labels, tfidf matrix, vocabulary) for the cards using LSA + KMeans."""
    from sklearn.cluster import KMeans
    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics import silhouette_score
    from sklearn.preprocessing import normalize

    docs = [_cluster_text(c) for c in cards]
    vec = TfidfVectorizer(
        stop_words="english",
        max_features=6000,
        sublinear_tf=True,
        min_df=2 if len(cards) >= 50 else 1,
        max_df=0.5 if len(cards) >= 50 else 1.0,
        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9\-]{2,}\b",
    )
    tfidf = vec.fit_transform(docs)
    vocab = list(vec.get_feature_names_out())
    n = len(cards)
    if n < MIN_CARDS_TO_CLUSTER or tfidf.shape[1] < 3:
        return [0] * n, tfidf, vocab
    comps = max(2, min(64, tfidf.shape[1] - 1, n - 1))
    emb = normalize(TruncatedSVD(n_components=comps, random_state=42).fit_transform(tfidf))
    k0 = _target_k(n)
    candidates = sorted({max(2, round(k0 * f)) for f in (0.6, 0.8, 1.0, 1.2, 1.4)})
    candidates = [k for k in candidates if k < n]
    best_k, best_sil, best_labels = candidates[0], -2.0, None
    for k in candidates:
        labels = KMeans(n_clusters=k, n_init=5, random_state=42).fit_predict(emb)
        if len(set(labels)) < 2:
            continue
        sil = float(silhouette_score(emb, labels, sample_size=min(n, 1200), random_state=42))
        if sil > best_sil:
            best_k, best_sil, best_labels = k, sil, labels
    log.info("niche clustering: n=%d k=%d silhouette=%.3f", n, best_k, best_sil)
    if best_labels is None:
        return [0] * n, tfidf, vocab
    return [int(x) for x in best_labels], tfidf, vocab


def _top_terms(tfidf: Any, members: list[int], vocab: list[str], n: int = 10) -> list[str]:
    """Terms common inside the cluster but rare overall (coverage x log-lift), generic words removed."""
    present = (tfidf > 0).astype(np.float32)
    cluster_df = np.asarray(present[members].mean(axis=0)).ravel()
    global_df = np.asarray(present.mean(axis=0)).ravel()
    lift = cluster_df / (global_df + 0.01)
    score = cluster_df * np.log1p(lift)
    out: list[str] = []
    for idx in np.argsort(-score):
        term = vocab[int(idx)]
        if cluster_df[int(idx)] < 0.12 and len(out) >= 3:
            break
        if term in GENERIC_TERMS or term.isdigit() or BATCH_CODE.fullmatch(term) or cluster_df[int(idx)] <= 0:
            continue
        out.append(term)
        if len(out) >= n:
            break
    return out


def _name_niche(
    cards: list[IdeaCard],
    terms: list[str],
    used: set[str],
    global_tags: Counter[str] | None = None,
    total_cards: int = 0,
) -> str:
    """Dominant distinctive tag (>=50% of cluster, over-represented vs corpus), else top terms."""
    tags = Counter(t.lower() for c in cards for t in c.niche_tags if t.lower() not in GENERIC_TAGS)
    name = ""
    for tag, cnt in tags.most_common(3):
        share = cnt / len(cards)
        base_rate = (global_tags[tag] / total_cards) if (global_tags and total_cards) else 0.0
        whole_corpus = len(cards) == total_cards
        if share >= 0.5 and (base_rate == 0.0 or whole_corpus or share / base_rate >= 1.5):
            name = tag
            break
    if not name:
        name = " ".join(terms[:3]) if terms else "general"
    base, i = name, 2
    while name in used:
        extra = next((t for t in terms if t not in name), None)
        name = f"{base} {extra}" if extra and i == 2 else f"{base} {i}"
        i += 1
    used.add(name)
    return name


def _slope(series: list[tuple[str, int]]) -> float:
    window = series[-WINDOW_MONTHS:]
    if len(window) < 2:
        return 0.0
    xs = np.arange(len(window), dtype=float)
    ys = np.array([v for _, v in window], dtype=float)
    return float(np.polyfit(xs, ys, 1)[0])


def _trend_status(slope: float, series: list[tuple[str, int]], size: int, size_threshold: float) -> str:
    window = [v for _, v in series[-WINDOW_MONTHS:]]
    mean = (sum(window) / len(window)) if window else 0.0
    rel = slope / max(1.0, mean)
    if len(window) >= 3 and rel >= 0.15 and slope > 0.05:
        return "rising"
    if size >= size_threshold and rel < 0.05:
        return "saturated"
    return "flat"


def _gap_sentence(card: IdeaCard) -> str:
    """Complaint-bearing sentence from the problem field, else from the free text."""
    for field_text in (card.problem, card.text):
        for sent in re.split(r"(?<=[.!?])\s+|\n+", " ".join(field_text.split())):
            if len(sent) >= 25 and COMPLAINT_CUES.search(sent):
                return sent[:240]
    return " ".join(card.problem.split())[:240]


def _evidence_for(store: KnowledgeBaseStore, card: IdeaCard, sentence: str) -> str:
    probe = sentence[:40].lower()
    for idx in range(12):
        ev_id = f"{card.id}#c{idx}"
        pos = store._chunk_pos.get(ev_id)
        if pos is None:
            break
        if probe and probe in store.chunks[pos].quote.lower():
            return ev_id
    return f"{card.id}#c0"


def _find_gaps(store: KnowledgeBaseStore, cards: list[IdeaCard], limit: int = 5) -> list[dict[str, str]]:
    scored: list[tuple[float, IdeaCard, str]] = []
    for c in cards:
        sent = _gap_sentence(c)
        if not sent:
            continue
        cues = len(COMPLAINT_CUES.findall(sent))
        scored.append((cues * 2.0 + (1.0 if c.problem else 0.0) + min(len(sent), 200) / 400, c, sent))
    scored.sort(key=lambda x: (-x[0], x[1].id))
    return [
        {"card_id": c.id, "evidence_id": _evidence_for(store, c, sent), "problem": sent[:180]}
        for _, c, sent in scored[:limit]
    ]


def compute_niches(store: KnowledgeBaseStore) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Cluster all cards; return niche dicts and a card_id -> niche name assignment."""
    cards = list(store.cards.values())
    if not cards:
        return [], {}
    labels, tfidf, vocab = cluster_cards(cards)
    groups: dict[int, list[int]] = defaultdict(list)
    for idx, lab in enumerate(labels):
        groups[lab].append(idx)

    sizes = sorted(len(v) for v in groups.values())
    median = sizes[len(sizes) // 2]
    size_threshold = max(30.0, 2.0 * median)
    used: set[str] = set()
    global_tags: Counter[str] = Counter(t.lower() for c in cards for t in set(c.niche_tags))
    niches: list[dict[str, Any]] = []
    assignment: dict[str, str] = {}
    for _, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        member_cards = [cards[i] for i in members]
        terms = _top_terms(tfidf, members, vocab)
        name = _name_niche(member_cards, terms, used, global_tags, len(cards))
        monthly: Counter[str] = Counter(_month_of(c) for c in member_cards)
        series = [(m, monthly.get(m, 0)) for m in _month_range(min(monthly), max(monthly))]
        slope = _slope(series)
        niches.append(
            {
                "name": name,
                "size": len(member_cards),
                "trend_slope": round(slope, 2),
                "trend_status": _trend_status(slope, series, len(member_cards), size_threshold),
                "monthly_series": [{"month": m, "mentions": n} for m, n in series],
                "gaps": _find_gaps(store, member_cards),
                "keywords": terms,
            }
        )
        for c in member_cards:
            assignment[c.id] = name
    niches.sort(key=lambda n: (-n["size"], n["name"]))
    return niches, assignment


def persist_niches(
    store: KnowledgeBaseStore, niches: list[dict[str, Any]], assignment: dict[str, str]
) -> None:
    with Session(store.engine) as s:
        s.execute(delete(NicheStatRow))
        s.execute(delete(NicheRow))
        s.flush()
        for n in niches:
            row = NicheRow(
                name=n["name"],
                size=n["size"],
                trend_slope=n["trend_slope"],
                trend_status=n["trend_status"],
                keywords=n.get("keywords", []),
                gaps=n["gaps"],
                computed_at=utcnow(),
            )
            s.add(row)
            s.flush()
            s.add_all(
                NicheStatRow(niche_id=row.id, month=p["month"], mentions=p["mentions"])
                for p in n["monthly_series"]
            )
        by_niche: dict[str, list[str]] = defaultdict(list)
        for cid, name in assignment.items():
            by_niche[name].append(cid)
        for name, ids in by_niche.items():
            for start in range(0, len(ids), 500):
                s.execute(update(CardRow).where(CardRow.id.in_(ids[start : start + 500])).values(niche=name))
        s.commit()
    store.card_niche.update(assignment)


def load_niches(store: KnowledgeBaseStore) -> list[dict[str, Any]]:
    with Session(store.engine) as s:
        rows = list(s.scalars(select(NicheRow).order_by(NicheRow.size.desc(), NicheRow.name)))
        stats: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for st in s.scalars(select(NicheStatRow).order_by(NicheStatRow.niche_id, NicheStatRow.month)):
            stats[st.niche_id].append({"month": st.month, "mentions": st.mentions})
        return [
            {
                "name": r.name,
                "size": r.size,
                "trend_slope": r.trend_slope,
                "trend_status": r.trend_status,
                "monthly_series": stats.get(r.id, []),
                "gaps": list(r.gaps or []),
            }
            for r in rows
        ]


def niches_are_current(store: KnowledgeBaseStore) -> bool:
    with Session(store.engine) as s:
        total = sum(s.scalars(select(NicheRow.size)))
    return total == len(store.cards) and not store.niches_dirty


def analyze_niches(store: KnowledgeBaseStore, refresh: bool = False) -> list[dict[str, Any]]:
    """Return niches (same shape as before); recompute + persist when cards changed or on refresh."""
    if not store.cards:
        return []
    if not refresh and niches_are_current(store):
        return load_niches(store)
    with store._lock:
        niches, assignment = compute_niches(store)
        persist_niches(store, niches, assignment)
        store.niches_dirty = False
    return [{k: v for k, v in n.items() if k != "keywords"} for n in niches]
