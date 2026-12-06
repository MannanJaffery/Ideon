"""Pure deterministic Verdict Engine (M11). No LLM calls."""

from __future__ import annotations

from dataclasses import dataclass, field

from ideon_schemas import (
    DimensionName,
    DimensionScore,
    GateStatus,
    HardGates,
    SensitivityResult,
    StabilityLabel,
    StudentProfile,
    VerdictLabel,
    VerdictResult,
    WhatIfProposal,
)

from .config import DEFAULT_WEIGHTS, VerdictConfig

FIRST_FIVE_DIMENSIONS = {
    DimensionName.DEMAND_PAIN.value,
    DimensionName.COMPETITION.value,
    DimensionName.DIFFERENTIATION.value,
    DimensionName.FEASIBILITY.value,
    DimensionName.RISK.value,
}


@dataclass
class VerdictInput:
    idea_id: str
    run_id: str
    version: int
    profile: StudentProfile
    scores: list[DimensionScore]
    n_sources: int
    n_platforms: int
    estimated_hours: float
    risk_blocker: str | None = None
    duplicate_product: str | None = None
    accepted_objections: list[str] = field(default_factory=list)


def apply_challenge_objections(
    scores: list[DimensionScore],
    accepted_objections: list[str],
    cfg: VerdictConfig,
) -> list[DimensionScore]:
    """Lower dimension score by 0.5 per accepted objection (max 1.0) and confidence by 0.1."""
    if not accepted_objections:
        return [s.model_copy(deep=True) for s in scores]

    counts: dict[str, int] = {}
    for dim in accepted_objections:
        counts[dim] = counts.get(dim, 0) + 1

    adjusted: list[DimensionScore] = []
    for s in scores:
        copy = s.model_copy(deep=True)
        n = counts.get(s.dimension.value, 0)
        if n > 0:
            penalty = min(cfg.challenge_max_penalty, n * cfg.challenge_penalty)
            copy.score = round(max(0.0, copy.score - penalty), 2)
            copy.confidence = round(max(0.0, copy.confidence - n * cfg.challenge_conf_penalty), 3)
        adjusted.append(copy)
    return adjusted


def evaluate_gates(
    inp: VerdictInput,
    score_map: dict[str, float],
    cfg: VerdictConfig,
) -> tuple[HardGates, VerdictLabel | None, str]:
    """Check the 4 hard gates first. A failed gate decides the verdict immediately."""
    failures: dict[str, str] = {}

    ev_status = GateStatus.PASS
    if inp.n_sources < cfg.min_evidence_sources or inp.n_platforms < cfg.min_evidence_platforms:
        ev_status = GateStatus.FAIL
        failures["evidence"] = (
            f"Need >= {cfg.min_evidence_sources} sources on >= {cfg.min_evidence_platforms} platforms "
            f"(got {inp.n_sources} sources on {inp.n_platforms} platforms)."
        )

    feas_status = GateStatus.PASS
    avail = inp.profile.total_available_hours
    if inp.estimated_hours > avail:
        feas_status = GateStatus.FAIL
        gap = round(inp.estimated_hours - avail, 1)
        failures["feasibility"] = (
            f"Estimated {inp.estimated_hours:.1f}h exceeds available {avail:.1f}h (gap: {gap}h)."
        )

    risk_status = GateStatus.PASS
    if inp.risk_blocker:
        risk_status = GateStatus.FAIL
        failures["risk"] = f"Legal/safety blocker: {inp.risk_blocker}"

    dup_status = GateStatus.PASS
    diff_score = score_map.get(DimensionName.DIFFERENTIATION.value, 0.0)
    if inp.duplicate_product and diff_score < 3.0:
        dup_status = GateStatus.FAIL
        failures["duplicate"] = (
            f"Matches existing product '{inp.duplicate_product}' with differentiation {diff_score:.1f} < 3.0."
        )

    gates = HardGates(
        evidence=ev_status,
        feasibility=feas_status,
        risk=risk_status,
        duplicate=dup_status,
        failure_reasons=failures,
    )

    if ev_status == GateStatus.FAIL:
        return gates, VerdictLabel.INSUFFICIENT_EVIDENCE, failures["evidence"]
    if feas_status == GateStatus.FAIL:
        return gates, VerdictLabel.NO_GO, failures["feasibility"]
    if risk_status == GateStatus.FAIL:
        return gates, VerdictLabel.NO_GO, failures["risk"]
    if dup_status == GateStatus.FAIL:
        return gates, VerdictLabel.NO_GO, failures["duplicate"]

    return gates, None, ""


def compute_weighted_score(score_map: dict[str, float], weights: dict[str, float]) -> float:
    total = sum(weights[d] * score_map.get(d, 0.0) for d in weights)
    return round(total / 5.0, 2)


def compute_confidence(scores: list[DimensionScore], n_sources: int) -> float:
    if not scores:
        return 0.0
    mean_conf = sum(s.confidence for s in scores) / len(scores)
    return round(0.7 * mean_conf + 0.3 * min(1.0, n_sources / 5.0), 4)


def decide_label(
    weighted_score: float,
    score_map: dict[str, float],
    cfg: VerdictConfig,
) -> tuple[VerdictLabel, str | None]:
    floor_breach = any(score_map.get(d, 0.0) < cfg.floor for d in FIRST_FIVE_DIMENSIONS)
    weakest = min(score_map, key=lambda k: score_map[k]) if score_map else None

    if weighted_score >= cfg.t_go and not floor_breach:
        return VerdictLabel.GO, weakest
    if weighted_score >= cfg.t_no:
        return VerdictLabel.PIVOT, weakest
    return VerdictLabel.NO_GO, weakest


def _redistribute_weights(weights: dict[str, float], target_dim: str, delta_pct: float) -> dict[str, float]:
    """Shift target_dim weight by +/- delta_pct (e.g. +0.20) and share the difference proportionally."""
    old_w = weights[target_dim]
    new_w = old_w * (1.0 + delta_pct)
    diff = old_w - new_w
    others_sum = sum(w for d, w in weights.items() if d != target_dim)

    updated: dict[str, float] = {}
    for d, w in weights.items():
        if d == target_dim:
            updated[d] = new_w
        elif others_sum > 0:
            updated[d] = w + diff * (w / others_sum)
        else:
            updated[d] = w
    return updated


def run_sensitivity(
    base_verdict: VerdictLabel,
    scores: list[DimensionScore],
    score_map: dict[str, float],
    weights: dict[str, float],
    cfg: VerdictConfig,
) -> SensitivityResult:
    """Perturb each weight +/-20% and least-confident score +/-1.0."""
    runs = 0
    flipped = 0
    flip_details: list[str] = []

    for dim in weights:
        for sign, pct in [("+", cfg.weight_delta_pct), ("-", -cfg.weight_delta_pct)]:
            w_mod = _redistribute_weights(weights, dim, pct)
            s_mod = compute_weighted_score(score_map, w_mod)
            v_mod, _ = decide_label(s_mod, score_map, cfg)
            runs += 1
            if v_mod != base_verdict:
                flipped += 1
                flip_details.append(f"weight({dim}) {sign}20% -> {v_mod.value} (score={s_mod:.1f})")

    if scores:
        least_conf = min(scores, key=lambda s: s.confidence)
        dim_name = least_conf.dimension.value
        for sign, delta in [("+", cfg.score_delta), ("-", -cfg.score_delta)]:
            s_copy = dict(score_map)
            s_copy[dim_name] = max(0.0, min(5.0, s_copy[dim_name] + delta))
            w_score = compute_weighted_score(s_copy, weights)
            v_mod, _ = decide_label(w_score, s_copy, cfg)
            runs += 1
            if v_mod != base_verdict:
                flipped += 1
                flip_details.append(f"score({dim_name}) {sign}1 -> {v_mod.value} (score={w_score:.1f})")

    return SensitivityResult(runs=runs, flipped=flipped, flip_details=flip_details)


def compute_what_would_make_go(
    base_verdict: VerdictLabel,
    base_stability: StabilityLabel,
    scores: list[DimensionScore],
    score_map: dict[str, float],
    weights: dict[str, float],
    cfg: VerdictConfig,
) -> list[WhatIfProposal]:
    """Find smallest single-dimension score increase that produces a GO (preferring STABLE GO)."""
    if base_verdict == VerdictLabel.GO and base_stability == StabilityLabel.STABLE:
        return []

    candidates: list[tuple[float, WhatIfProposal]] = []
    for dim_enum in DimensionName:
        dim = dim_enum.value
        orig = score_map.get(dim, 0.0)
        best: tuple[float, WhatIfProposal] | None = None
        for step in [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]:
            new_val = min(5.0, orig + step)
            if new_val <= orig:
                continue
            s_copy = dict(score_map)
            s_copy[dim] = new_val
            new_score = compute_weighted_score(s_copy, weights)
            new_verdict, _ = decide_label(new_score, s_copy, cfg)
            if new_verdict != VerdictLabel.GO:
                continue
            sens = run_sensitivity(new_verdict, scores, s_copy, weights, cfg)
            is_stable = sens.flipped == 0
            proposal = WhatIfProposal(
                change=f"Raise {dim} from {orig:.1f} to {new_val:.1f}",
                dimension=dim_enum,
                delta=round(new_val - orig, 2),
                new_score=new_score,
                new_verdict=VerdictLabel.GO,
            )
            priority = step + (0.0 if is_stable else 10.0)
            if best is None or priority < best[0]:
                best = (priority, proposal)
            if is_stable:
                break  # smallest *stable* GO for this dimension; a borderline GO is only a fallback
        if best is not None:
            candidates.append(best)

    candidates.sort(key=lambda item: item[0])
    return [proposal for _, proposal in candidates[:3]]


def evaluate_verdict(inp: VerdictInput, cfg: VerdictConfig | None = None) -> VerdictResult:
    """Compute complete deterministic VerdictResult."""
    cfg = cfg or VerdictConfig()
    weights_table = cfg.weights_by_goal or DEFAULT_WEIGHTS
    weights = dict(weights_table[inp.profile.goal.value])

    adjusted_scores = apply_challenge_objections(inp.scores, inp.accepted_objections, cfg)
    score_map = {s.dimension.value: s.score for s in adjusted_scores}

    gates, gate_verdict, gate_reason = evaluate_gates(inp, score_map, cfg)
    weighted_score = compute_weighted_score(score_map, weights)
    confidence = compute_confidence(adjusted_scores, inp.n_sources)

    if gate_verdict is not None:
        return VerdictResult(
            idea_id=inp.idea_id,
            version=inp.version,
            run_id=inp.run_id,
            verdict=gate_verdict,
            stability=StabilityLabel.STABLE,
            score=weighted_score,
            confidence=confidence,
            gates=gates,
            weights=weights,
            thresholds={"T_go": cfg.t_go, "T_no": cfg.t_no, "floor": cfg.floor},
            scores=adjusted_scores,
            weakest_dimension=min(score_map, key=lambda k: score_map[k]) if score_map else None,
            what_would_make_go=[],
            sensitivity=SensitivityResult(runs=0, flipped=0),
            versions={
                "engine": cfg.engine_version,
                "rubrics": cfg.rubric_bundle_version,
                "profile_weights": cfg.profile_weights_version,
            },
            reason=gate_reason,
        )

    if confidence < cfg.min_confidence:
        return VerdictResult(
            idea_id=inp.idea_id,
            version=inp.version,
            run_id=inp.run_id,
            verdict=VerdictLabel.INSUFFICIENT_EVIDENCE,
            stability=StabilityLabel.STABLE,
            score=weighted_score,
            confidence=confidence,
            gates=gates,
            weights=weights,
            thresholds={"T_go": cfg.t_go, "T_no": cfg.t_no, "floor": cfg.floor},
            scores=adjusted_scores,
            weakest_dimension=min(score_map, key=lambda k: score_map[k]) if score_map else None,
            what_would_make_go=[],
            sensitivity=SensitivityResult(runs=0, flipped=0),
            versions={
                "engine": cfg.engine_version,
                "rubrics": cfg.rubric_bundle_version,
                "profile_weights": cfg.profile_weights_version,
            },
            reason=f"Confidence {confidence:.2f} is below minimum {cfg.min_confidence:.2f}; abstaining.",
        )

    verdict_label, weakest = decide_label(weighted_score, score_map, cfg)
    sensitivity = run_sensitivity(verdict_label, adjusted_scores, score_map, weights, cfg)
    stability = StabilityLabel.BORDERLINE if sensitivity.flipped > 0 else StabilityLabel.STABLE
    what_if = compute_what_would_make_go(verdict_label, stability, adjusted_scores, score_map, weights, cfg)

    return VerdictResult(
        idea_id=inp.idea_id,
        version=inp.version,
        run_id=inp.run_id,
        verdict=verdict_label,
        stability=stability,
        score=weighted_score,
        confidence=confidence,
        gates=gates,
        weights=weights,
        thresholds={"T_go": cfg.t_go, "T_no": cfg.t_no, "floor": cfg.floor},
        scores=adjusted_scores,
        weakest_dimension=weakest,
        what_would_make_go=what_if,
        sensitivity=sensitivity,
        versions={
            "engine": cfg.engine_version,
            "rubrics": cfg.rubric_bundle_version,
            "profile_weights": cfg.profile_weights_version,
        },
        reason=f"Weighted score {weighted_score:.1f} ({verdict_label.value}, {stability.value}).",
    )
