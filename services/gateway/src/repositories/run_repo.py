"""Run ownership index: which user started which orchestrator run."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..db import RunOwnerRow


class RunRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def register(self, run_id: str, user_id: str, workflow: str, idea_id: str | None = None) -> None:
        if self.db.get(RunOwnerRow, run_id) is None:
            self.db.add(RunOwnerRow(run_id=run_id, user_id=user_id, workflow=workflow, idea_id=idea_id))
            self.db.commit()

    def get(self, run_id: str) -> RunOwnerRow | None:
        return self.db.get(RunOwnerRow, run_id)

    def owner_of(self, run_id: str) -> str | None:
        row = self.get(run_id)
        return row.user_id if row else None
