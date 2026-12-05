"""Repository layer for ideas, versions, and verdicts (M2)."""

from __future__ import annotations

import uuid
from typing import Any

from ideon_schemas import VerdictResult
from sqlalchemy.orm import Session

from ..db import DimensionScoreRow, IdeaRow, IdeaVersionRow, VerdictRow


class IdeaRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_ideas(self, user_id: str) -> list[dict[str, Any]]:
        rows = (
            self.db.query(IdeaRow)
            .filter(IdeaRow.user_id == user_id)
            .order_by(IdeaRow.created_at.desc())
            .all()
        )
        results: list[dict[str, Any]] = []
        for idea in rows:
            latest_ver = (
                self.db.query(IdeaVersionRow)
                .filter(IdeaVersionRow.idea_id == idea.id)
                .order_by(IdeaVersionRow.version.desc())
                .first()
            )
            latest_verdict = None
            if latest_ver is not None:
                v_row = (
                    self.db.query(VerdictRow)
                    .filter(VerdictRow.version_id == latest_ver.id)
                    .order_by(VerdictRow.created_at.desc())
                    .first()
                )
                if v_row is not None:
                    latest_verdict = v_row.payload
            results.append(
                {
                    "id": idea.id,
                    "title": idea.title,
                    "source": idea.source,
                    "created_at": idea.created_at.isoformat(),
                    "latest_version": latest_ver.version if latest_ver else 0,
                    "latest_verdict": latest_verdict,
                }
            )
        return results

    def get_idea(self, idea_id: str, user_id: str) -> IdeaRow | None:
        """Return the idea only when it belongs to ``user_id`` (None otherwise: never leak existence)."""
        return self.db.query(IdeaRow).filter(IdeaRow.id == idea_id, IdeaRow.user_id == user_id).first()

    def get_versions(self, idea_id: str) -> list[dict[str, Any]]:
        versions = (
            self.db.query(IdeaVersionRow)
            .filter(IdeaVersionRow.idea_id == idea_id)
            .order_by(IdeaVersionRow.version.asc())
            .all()
        )
        out: list[dict[str, Any]] = []
        for ver in versions:
            v_row = self.db.query(VerdictRow).filter(VerdictRow.version_id == ver.id).first()
            out.append(
                {
                    "version": ver.version,
                    "text": ver.text,
                    "created_at": ver.created_at.isoformat(),
                    "verdict": v_row.payload if v_row else None,
                }
            )
        return out

    def save_idea_verdict(
        self,
        user_id: str,
        title: str,
        idea_text: str,
        source: str,
        verdict: VerdictResult,
    ) -> None:
        idea = self.db.query(IdeaRow).filter(IdeaRow.id == verdict.idea_id).first()
        if idea is None:
            idea = IdeaRow(id=verdict.idea_id, user_id=user_id, title=title, source=source)
            self.db.add(idea)

        ver_id = f"{verdict.idea_id}_v{verdict.version}_{uuid.uuid4().hex[:6]}"
        ver_row = IdeaVersionRow(id=ver_id, idea_id=verdict.idea_id, version=verdict.version, text=idea_text)
        self.db.add(ver_row)

        verdict_id = f"vrd_{uuid.uuid4().hex[:10]}"
        v_row = VerdictRow(
            id=verdict_id,
            version_id=ver_id,
            run_id=verdict.run_id,
            verdict=verdict.verdict.value,
            stability=verdict.stability.value,
            score=verdict.score,
            confidence=verdict.confidence,
            payload=verdict.model_dump(mode="json"),
        )
        self.db.add(v_row)

        for ds in verdict.scores:
            self.db.add(
                DimensionScoreRow(
                    id=f"ds_{uuid.uuid4().hex[:10]}",
                    verdict_id=verdict_id,
                    dimension=ds.dimension.value,
                    score=ds.score,
                    conf=ds.confidence,
                    evidence=ds.evidence_ids,
                )
            )
        self.db.commit()
