"""SQLAlchemy ORM models for M2 Postgres application data."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ProfileRow(Base):
    __tablename__ = "profiles"
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), primary_key=True)
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    hours_per_week: Mapped[float] = mapped_column(Float, default=10.0)
    weeks_available: Mapped[int] = mapped_column(Integer, default=12)
    team_size: Mapped[int] = mapped_column(Integer, default=1)
    compute: Mapped[str] = mapped_column(String(32), default="laptop")
    goal: Mapped[str] = mapped_column(String(32), default="portfolio")
    interests: Mapped[list[str]] = mapped_column(JSON, default=list)
    profile_version: Mapped[int] = mapped_column(Integer, default=1)


class IdeaRow(Base):
    __tablename__ = "ideas"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(32), default="own")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class IdeaVersionRow(Base):
    __tablename__ = "idea_versions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idea_id: Mapped[str] = mapped_column(String(64), ForeignKey("ideas.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    text: Mapped[str] = mapped_column(Text)
    change: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class VerdictRow(Base):
    __tablename__ = "verdicts"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version_id: Mapped[str] = mapped_column(String(64), ForeignKey("idea_versions.id"), index=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    verdict: Mapped[str] = mapped_column(String(32))
    stability: Mapped[str] = mapped_column(String(32))
    score: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class DimensionScoreRow(Base):
    __tablename__ = "dimension_scores"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    verdict_id: Mapped[str] = mapped_column(String(64), ForeignKey("verdicts.id"), index=True)
    dimension: Mapped[str] = mapped_column(String(64))
    score: Mapped[float] = mapped_column(Float)
    conf: Mapped[float] = mapped_column(Float)
    evidence: Mapped[list[str]] = mapped_column(JSON, default=list)


class ApprovalRow(Base):
    __tablename__ = "approvals"
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    action: Mapped[str] = mapped_column(String(128))
    decision: Mapped[str] = mapped_column(String(32), default="pending")


class TraceIndexRow(Base):
    __tablename__ = "traces_index"
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="running")


class RunOwnerRow(Base):
    """Maps an orchestrator run to the user that started it (ownership checks on /runs/*)."""

    __tablename__ = "run_owners"
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), index=True)
    workflow: Mapped[str] = mapped_column(String(32), default="validate")
    idea_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ConversationRow(Base):
    __tablename__ = "conversations"
    idea_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    turns: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def make_engine(database_url: str | None = None) -> Engine:
    url = database_url or settings.database_url
    connect_args = {"check_same_thread": False} if _is_sqlite(url) else {}
    engine = create_engine(url, connect_args=connect_args, future=True, pool_pre_ping=not _is_sqlite(url))
    if _is_sqlite(url):  # enforce FKs like Postgres does, so ordering bugs show up in local runs and tests

        @event.listens_for(engine, "connect")
        def _fk_pragma(dbapi_conn: Any, _record: Any) -> None:
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


def run_migrations(database_url: str | None = None) -> None:
    """Apply Alembic migrations up to ``head`` (used for Postgres deployments)."""
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config()
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", (database_url or settings.database_url).replace("%", "%%"))
    command.upgrade(cfg, "head")


def init_db(database_url: str | None = None, engine: Engine | None = None) -> None:
    """Postgres: ``alembic upgrade head``. SQLite (local/tests): ``create_all`` fallback."""
    url = database_url or settings.database_url
    if _is_sqlite(url):
        Base.metadata.create_all(engine or make_engine(url))
    else:
        run_migrations(url)


def make_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    url = database_url or settings.database_url
    engine = make_engine(url)
    if _is_sqlite(url):
        Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


SessionLocal = make_session_factory()


def get_db() -> Any:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
