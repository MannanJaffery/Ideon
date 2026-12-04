import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import { VerdictCard } from "./components/VerdictCard";
import type { VerdictResult } from "./api";

const SAMPLE_VERDICT: VerdictResult = {
  idea_id: "idea_5",
  version: 1,
  run_id: "run_90",
  verdict: "GO",
  stability: "BORDERLINE",
  score: 70.5,
  confidence: 0.74,
  gates: { evidence: "pass", feasibility: "pass", risk: "pass", duplicate: "pass" },
  weights: { demand_pain: 15, competition: 15, differentiation: 15, feasibility: 25, risk: 10, learning: 20 },
  scores: [
    {
      dimension: "competition",
      score: 2.0,
      confidence: 0.8,
      evidence_ids: ["card_1#c0"],
      reason: "Moderate competition in target segment.",
      rubric_version: "competition@v3",
      model: "scorer-lora@v2",
    },
  ],
  weakest_dimension: "competition",
  what_would_make_go: [
    {
      change: "Raise competition from 2.0 to 3.0",
      dimension: "competition",
      delta: 1.0,
      new_score: 73.5,
      new_verdict: "GO",
    },
  ],
  sensitivity: { runs: 14, flipped: 3 },
};

describe("Ideon UI Components", () => {
  it("renders App navigation tabs and profile form", () => {
    render(<App />);
    expect(screen.getByText("Ideon")).toBeInTheDocument();
    fireEvent.click(screen.getByText("PROFILE"));
    expect(screen.getByText("Student Profile")).toBeInTheDocument();
  });

  it("renders VerdictCard with BORDERLINE badge, Challenge, and What-If actions", () => {
    const onChallenge = vi.fn();
    const onWhatIf = vi.fn();
    render(
      <VerdictCard verdict={SAMPLE_VERDICT} onChallenge={onChallenge} onApplyWhatIf={onWhatIf} />
    );
    expect(screen.getByText("GO")).toBeInTheDocument();
    expect(screen.getByText("BORDERLINE")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Challenge"));
    expect(onChallenge).toHaveBeenCalledWith("competition", "Moderate competition in target segment.");
    fireEvent.click(screen.getByText("Apply (Create v2)"));
    expect(onWhatIf).toHaveBeenCalledTimes(1);
  });

  it("renders INSUFFICIENT_EVIDENCE explanation without guessing", () => {
    render(
      <VerdictCard
        verdict={{
          ...SAMPLE_VERDICT,
          verdict: "INSUFFICIENT_EVIDENCE",
          stability: "STABLE",
          gates: { ...SAMPLE_VERDICT.gates, evidence: "fail" },
          what_would_make_go: [],
          reason: "Need >= 3 independent sources on >= 2 platforms.",
        }}
      />
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Insufficient Evidence:");
  });
});
