import React from "react";
import type { VerdictResult, WhatIfProposal } from "../api";

interface Props {
  verdict: VerdictResult;
  onChallenge?: (dimension: string, claimText: string) => void;
  onApplyWhatIf?: (proposal: WhatIfProposal) => void;
}

const BADGE_COLORS: Record<VerdictResult["verdict"], string> = {
  GO: "#15803d",
  PIVOT: "#b45309",
  "NO-GO": "#b91c1c",
  INSUFFICIENT_EVIDENCE: "#475569",
};

export const VerdictCard: React.FC<Props> = ({ verdict, onChallenge, onApplyWhatIf }) => {
  return (
    <section className="card verdict-card" aria-label="Verdict Card">
      <header className="verdict-header">
        <div>
          <span
            className="verdict-badge"
            style={{ backgroundColor: BADGE_COLORS[verdict.verdict] }}
          >
            {verdict.verdict}
          </span>
          <span className="stability-pill">{verdict.stability}</span>
          <span className="version-pill">v{verdict.version}</span>
        </div>
        <div className="score-summary">
          <strong>Score: {verdict.score.toFixed(1)}/100</strong>
          <span>Confidence: {(verdict.confidence * 100).toFixed(0)}%</span>
        </div>
      </header>

      {verdict.verdict === "INSUFFICIENT_EVIDENCE" && (
        <div className="alert-box" role="alert">
          <strong>Insufficient Evidence:</strong> {verdict.reason || "Missing required independent sources. The system abstains instead of guessing."}
        </div>
      )}

      <div className="gates-row">
        {(["evidence", "feasibility", "risk", "duplicate"] as const).map((g) => (
          <span key={g} className={`gate-pill ${verdict.gates[g]}`}>
            {g}: {verdict.gates[g].toUpperCase()}
          </span>
        ))}
      </div>

      <div className="dimensions-list">
        {verdict.scores.map((s) => (
          <div key={s.dimension} className="dimension-row">
            <div className="dim-top">
              <strong>{s.dimension}</strong>
              <span>
                {s.score.toFixed(1)}/5 (weight {verdict.weights[s.dimension] ?? 0}%, conf{" "}
                {(s.confidence * 100).toFixed(0)}%)
              </span>
            </div>
            <p className="dim-reason">{s.reason}</p>
            <div className="dim-meta">
              <span>Evidence: {s.evidence_ids.join(", ") || "None"}</span>
              {onChallenge && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => onChallenge(s.dimension, s.reason)}
                >
                  Challenge
                </button>
              )}
            </div>
          </div>
        ))}
      </div>

      {verdict.what_would_make_go.length > 0 && (
        <div className="whatif-box">
          <h4>What would make this GO?</h4>
          {verdict.what_would_make_go.map((p, idx) => (
            <div key={idx} className="whatif-row">
              <span>
                {p.change} → {p.new_score.toFixed(1)} ({p.new_verdict})
              </span>
              {onApplyWhatIf && (
                <button type="button" className="btn-primary" onClick={() => onApplyWhatIf(p)}>
                  Apply (Create v{verdict.version + 1})
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      <footer className="verdict-footer">
        Sensitivity: {verdict.sensitivity.runs} runs, {verdict.sensitivity.flipped} flipped
      </footer>
    </section>
  );
};
