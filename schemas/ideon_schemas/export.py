"""Export all Pydantic schemas to JSON Schema files in schemas/json/."""

import json
from pathlib import Path

from pydantic import BaseModel

from ideon_schemas.models import (
    ApprovalRequest,
    ClaimCheckRequest,
    ClaimCheckResponse,
    DimensionScore,
    EvidenceItem,
    IdeaCard,
    StudentProfile,
    TraceRecord,
    VerdictResult,
)

MODELS: dict[str, type[BaseModel]] = {
    "idea_card": IdeaCard,
    "student_profile": StudentProfile,
    "evidence_item": EvidenceItem,
    "dimension_score": DimensionScore,
    "verdict_result": VerdictResult,
    "trace_record": TraceRecord,
    "approval_request": ApprovalRequest,
    "claim_check_request": ClaimCheckRequest,
    "claim_check_response": ClaimCheckResponse,
}


def export_all(output_dir: Path | None = None) -> list[Path]:
    target = output_dir or Path(__file__).resolve().parent.parent / "json"
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, model in MODELS.items():
        path = target / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written


if __name__ == "__main__":
    files = export_all()
    print(f"Exported {len(files)} JSON schemas.")
