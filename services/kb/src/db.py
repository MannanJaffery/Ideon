"""SQLAlchemy persistence layer for the Knowledge Base (cards, sources, niches, ingestion runs).

Postgres is used when ``DATABASE_URL`` / ``KB_DATABASE_URL`` points at it; otherwise a sqlite file under
``KB_DATA_DIR`` is used so the KB survives restarts with zero infrastructure.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import StaticPool

_TRACKING_PARAMS = {"ref", "ref_src", "fbclid", "gclid"}


def utcnow() -> datetime:
    return datetime.now(UTC)


def normalize_url(url: str) -> str:
    """Canonical form used for deduplication (case-insensitive host, no fragment, no tracking params)."""
    raw = url.strip()
    parts = urlsplit(raw)
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
        ]
    )
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower() or "https", host, path, query, "")).lower()


class Base(DeclarativeBase):
    pass


class CardRow(Base):
    __tablename__ = "cards"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    norm_url: Mapped[str] = mapped_column(String(1024), unique=True, index=True)
    name: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    problem: Mapped[str] = mapped_column(Text, default="")
    customer: Mapped[str] = mapped_column(Text, default="")
    niche_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    stage: Mapped[str] = mapped_column(String(64), default="unknown")
    funding_usd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    url: Mapped[str] = mapped_column(Text)
    published_at: Mapped[str] = mapped_column(String(32), default="")
    fetched_at: Mapped[str] = mapped_column(String(32), default="")
    text: Mapped[str] = mapped_column(Text)
    niche: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    run_id: Mapped[str] = mapped_column(String(64), default="manual")
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CardSourceRow(Base):
    """Every (source, url) observation that resolved to a canonical card, incl. dropped duplicates."""

    __tablename__ = "card_sources"
    __table_args__ = (UniqueConstraint("card_id", "source", "norm_url", name="uq_card_source"),)

    pk: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    card_id: Mapped[str] = mapped_column(String(64), ForeignKey("cards.id"), index=True)
    source: Mapped[str] = mapped_column(String(64))
    url: Mapped[str] = mapped_column(Text)
    norm_url: Mapped[str] = mapped_column(String(1024))
    run_id: Mapped[str] = mapped_column(String(64), default="manual")
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NicheRow(Base):
    __tablename__ = "niches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    trend_slope: Mapped[float] = mapped_column(Float, default=0.0)
    trend_status: Mapped[str] = mapped_column(String(16), default="flat")
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    gaps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NicheStatRow(Base):
    __tablename__ = "niche_stats"
    __table_args__ = (UniqueConstraint("niche_id", "month", name="uq_niche_month"),)

    pk: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    niche_id: Mapped[int] = mapped_column(Integer, ForeignKey("niches.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))
    mentions: Mapped[int] = mapped_column(Integer, default=0)


class IngestionRunRow(Base):
    __tablename__ = "ingestion_runs"

    pk: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    added: Mapped[int] = mapped_column(Integer, default=0)
    dropped: Mapped[int] = mapped_column(Integer, default=0)
    total_cards: Mapped[int] = mapped_column(Integer, default=0)
    by_source: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)


def default_data_dir() -> Path:
    return Path(os.getenv("KB_DATA_DIR", "data/kb"))


def resolve_database_url(explicit: str | None = None, data_dir: Path | None = None) -> str:
    """Explicit arg > KB_DATABASE_URL > DATABASE_URL > sqlite file in the data dir."""
    url = explicit or os.getenv("KB_DATABASE_URL") or os.getenv("DATABASE_URL")
    if url:
        return url
    target = (data_dir or default_data_dir()) / "kb.db"
    target.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{target.as_posix()}"


def make_engine(url: str) -> Engine:
    if url in {"sqlite://", "sqlite:///:memory:"}:
        return create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
        )
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False}, future=True)
    return create_engine(_pick_pg_driver(url), pool_pre_ping=True, future=True)


def _pick_pg_driver(url: str) -> str:
    """Use psycopg (v3) when installed, else fall back to psycopg2 for bare/psycopg URLs."""
    if not url.startswith("postgres"):
        return url
    scheme, _, rest = url.partition("://")
    base = "postgresql" if scheme.startswith("postgres") else scheme.split("+")[0]
    try:
        import psycopg  # noqa: F401

        return f"{base}+psycopg://{rest}"
    except ImportError:
        return f"{base}+psycopg2://{rest}"
