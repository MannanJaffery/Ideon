"""Shared Pydantic v2 schemas matching Project_Guide.pdf Section 2."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class GoalType(str, Enum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE_PROJECT = "course_project"


class ComputeTier(str, Enum):
    LAPTOP = "laptop"
    FREE_GPU = "free_gpu"
    PAID = "paid"


class DimensionName(str, Enum):
    DEMAND_PAIN = "demand_pain"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


class VerdictLabel(str, Enum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class StabilityLabel(str, Enum):
    STABLE = "STABLE"
    BORDERLINE = "BORDERLINE"


class GateStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"


class TraceKind(str, Enum):
    TOOL_CALL = "tool_call"
    LLM_CALL = "llm_call"
    DECISION = "decision"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DECLINED = "declined"


class IdeaCard(BaseModel):
    """Canonical idea card stored in M6 Knowledge Base."""

    id: str = Field(..., min_length=1, examples=["card_8f21"])
    name: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    problem: str = ""
    customer: str = ""
    niche_tags: list[str] = Field(default_factory=list)
    stage: str = "unknown"
    funding_usd: int | None = Field(default=None, ge=0)
    source: str = Field(..., min_length=1, examples=["hackernews", "yc", "github", "producthunt", "reddit"])
    url: str = Field(..., min_length=1)
    published_at: str = ""
    fetched_at: str = Field(default_factory=lambda: datetime.now(UTC).date().isoformat())
    text: str = Field(..., min_length=1)


class StudentProfile(BaseModel):
    """Student profile stored in M2 and used to personalize feasibility & weights."""

    user_id: str = Field(..., min_length=1)
    skills: list[str] = Field(default_factory=list)
    hours_per_week: float = Field(..., gt=0, le=168)
    weeks_available: int = Field(..., gt=0, le=104)
    team_size: int = Field(default=1, ge=1, le=20)
    compute: ComputeTier = ComputeTier.LAPTOP
    goal: GoalType = GoalType.PORTFOLIO
    interests: list[str] = Field(default_factory=list)
    profile_version: int = Field(default=1, ge=1)

    @property
    def total_available_hours(self) -> float:
        return self.hours_per_week * self.weeks_available * self.team_size


class EvidenceItem(BaseModel):
    """Retrieved evidence snippet linked to a specific KB card chunk."""

    evidence_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]+#c\d+$", examples=["card_8f21#c2"])
    card_id: str = Field(..., min_length=1)
    quote: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    url: str = Field(..., min_length=1)
    retrieved_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    score: float | None = None


class DimensionScore(BaseModel):
    """Output of a single validation scorer (M9 using M10)."""

    dimension: DimensionName
    score: float = Field(..., ge=0.0, le=5.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    features: dict[str, float | int | str | bool] = Field(default_factory=dict)
    reason: str = Field(..., min_length=1)
    rubric_version: str = Field(..., min_length=1, examples=["demand_pain@v3"])
    model: str = Field(..., min_length=1, examples=["scorer-lora@v2"])
    abstained: bool = False

    @field_validator("score")
    @classmethod
    def round_half_step(cls, v: float) -> float:
        return round(v, 2)


class HardGates(BaseModel):
    """Four deterministic hard gates evaluated before scoring in M11."""

    evidence: GateStatus
    feasibility: GateStatus
    risk: GateStatus
    duplicate: GateStatus
    failure_reasons: dict[str, str] = Field(default_factory=dict)


class WhatIfProposal(BaseModel):
    """Actionable change computed by M11 to flip a verdict to GO."""

    change: str
    dimension: DimensionName | None = None
    delta: float = 0.0
    new_score: float
    new_verdict: VerdictLabel


class SensitivityResult(BaseModel):
    """Result of +/-20% weight and +/-1 least-confident score perturbation."""

    runs: int = Field(..., ge=0)
    flipped: int = Field(..., ge=0)
    flip_details: list[str] = Field(default_factory=list)


class VerdictResult(BaseModel):
    """Complete deterministic verdict produced by M11 Verdict Engine."""

    idea_id: str
    version: int = Field(default=1, ge=1)
    run_id: str
    verdict: VerdictLabel
    stability: StabilityLabel
    score: float = Field(..., ge=0.0, le=100.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    gates: HardGates
    weights: dict[str, float]
    thresholds: dict[str, float]
    scores: list[DimensionScore]
    weakest_dimension: str | None = None
    what_would_make_go: list[WhatIfProposal] = Field(default_factory=list)
    sensitivity: SensitivityResult
    versions: dict[str, str] = Field(default_factory=dict)
    reason: str = ""


class TraceRecord(BaseModel):
    """Observability trace record emitted to M13 for every agent/tool/decision step."""

    run_id: str
    step_id: int = Field(..., ge=0)
    parent_step: int | None = None
    agent: str
    kind: TraceKind
    tool: str | None = None
    input: Any = ""
    output: Any = ""
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    latency_ms: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    model: str | None = None
    cache_hit: bool = False
    error: str | None = None
    ts: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ApprovalRequest(BaseModel):
    """Human-in-the-loop budget/deep-search approval record."""

    run_id: str
    action: str
    estimated_cost_usd: float = Field(..., ge=0.0)
    reason: str
    decision: ApprovalStatus = ApprovalStatus.PENDING


class ClaimCheckItem(BaseModel):
    """Single claim submitted to M12 Critic for evidence verification."""

    claim_id: str
    text: str
    evidence_ids: list[str] = Field(default_factory=list)
    dimension: DimensionName | None = None


class ClaimCheckRequest(BaseModel):
    claims: list[ClaimCheckItem]


class ClaimCheckResult(BaseModel):
    claim_id: str
    supported: bool
    reason: str
    verified_evidence_ids: list[str] = Field(default_factory=list)


class ClaimCheckResponse(BaseModel):
    results: list[ClaimCheckResult]
