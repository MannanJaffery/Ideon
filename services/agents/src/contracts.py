"""Pydantic schemas for agent inputs/outputs (also rendered as the JSON schema shown to the model)."""

from __future__ import annotations

from typing import Any, Literal

from ideon_schemas import DimensionName, EvidenceItem, StudentProfile
from pydantic import BaseModel, Field


class IdeaOut(BaseModel):
    idea_id: str | None = Field(default=None, max_length=64)
    title: str = Field(..., min_length=3, max_length=120)
    text: str = Field(..., min_length=20, max_length=700)
    evidence_ids: list[str] = Field(..., min_length=1, max_length=8)
    estimated_hours: float = Field(..., gt=0, le=5000)


class IdeatorOut(BaseModel):
    ideas: list[IdeaOut] = Field(..., min_length=1, max_length=5)


class GapItemOut(BaseModel):
    problem: str = Field(..., min_length=5, max_length=300)
    evidence_ids: list[str] = Field(..., min_length=1, max_length=6)


class GapAnalysisOut(BaseModel):
    idea_id: str
    gaps: list[GapItemOut] = Field(default_factory=list, max_length=6)
    wedge: str = Field(..., min_length=5, max_length=300)


class GapOut(BaseModel):
    analyses: list[GapAnalysisOut]


class ObjectionOut(BaseModel):
    idea_id: str
    objection: str = Field(..., min_length=10, max_length=400)
    severity: Literal["fatal", "major", "minor"]
    dimension: DimensionName
    evidence_ids: list[str] = Field(..., min_length=1, max_length=6)


class SkepticOut(BaseModel):
    objections: list[ObjectionOut] = Field(default_factory=list, max_length=15)


# ---- request models ------------------------------------------------------------------------------
class Candidate(BaseModel):
    idea_id: str
    title: str
    text: str
    evidence_ids: list[str] = Field(default_factory=list)
    estimated_hours: float = 40.0
    origin: str = "llm"


class IdeateRequest(BaseModel):
    profile: StudentProfile
    niche_wish: str = ""
    niches: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    revise: list[dict[str, Any]] = Field(default_factory=list)
    count: int = Field(default=3, ge=1, le=5)


class GapRequest(BaseModel):
    candidates: list[Candidate]
    evidence: list[EvidenceItem]


class SkepticRequest(BaseModel):
    candidates: list[Candidate]
    gaps: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[EvidenceItem]
    profile: StudentProfile


class ResolveRequest(BaseModel):
    candidates: list[Candidate]
    objections: list[dict[str, Any]]
    evidence: list[EvidenceItem]
    profile: StudentProfile
    round: int = Field(default=1, ge=1, le=3)
    max_rounds: int = Field(default=3, ge=1, le=3)
