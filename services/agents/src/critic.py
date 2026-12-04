"""M12 Critic & Guardrails: claim verification against evidence IDs and input/injection rails."""

from __future__ import annotations

import re

from ideon_schemas import ClaimCheckRequest, ClaimCheckResponse, ClaimCheckResult, EvidenceItem

INJECTION_RX = re.compile(
    r"(?i)(ignore\s+previous\s+instructions|override\s+verdict|system\s*:|<\|im_start\|>)"
)


def check_input_rail(text: str) -> tuple[bool, str | None]:
    if not text.strip():
        return False, "Input text cannot be empty."
    if INJECTION_RX.search(text):
        return False, "Input blocked by M12 injection guardrail."
    return True, None


def verify_claims(req: ClaimCheckRequest, evidence_pool: list[EvidenceItem]) -> ClaimCheckResponse:
    """Verify each claim has real, non-empty evidence_ids present in the KB evidence pool."""
    valid_ids = {e.evidence_id: e for e in evidence_pool}
    results: list[ClaimCheckResult] = []
    for claim in req.claims:
        if INJECTION_RX.search(claim.text):
            results.append(
                ClaimCheckResult(
                    claim_id=claim.claim_id,
                    supported=False,
                    reason="Claim rejected by prompt-injection guardrail.",
                    verified_evidence_ids=[],
                )
            )
            continue

        matched = [eid for eid in claim.evidence_ids if eid in valid_ids]
        if not matched:
            results.append(
                ClaimCheckResult(
                    claim_id=claim.claim_id,
                    supported=False,
                    reason="No valid KB evidence_ids cited; claim discarded.",
                    verified_evidence_ids=[],
                )
            )
        else:
            results.append(
                ClaimCheckResult(
                    claim_id=claim.claim_id,
                    supported=True,
                    reason=f"Verified against {len(matched)} KB evidence item(s).",
                    verified_evidence_ids=matched,
                )
            )
    return ClaimCheckResponse(results=results)
