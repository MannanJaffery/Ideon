import type { Run, RunEvent } from "../../api";

export const STAGE_LABELS: Record<string, string> = {
  intake: "Intake",
  niche_analysis: "Niche analysis",
  scouting: "Scouting",
  ideator: "Ideator",
  gap_analyst: "Gap analyst",
  skeptic: "Skeptic",
  critic: "Critic",
  evidence: "Evidence",
  estimate: "Estimate",
  scorers: "Scorers",
  verdict: "Verdict",
  stability: "Stability",
  persist: "Persist",
};

export const STAGE_DESCRIPTIONS: Record<string, string> = {
  intake: "Reading your idea and profile",
  niche_analysis: "Measuring niche size and trend from the knowledge base",
  scouting: "Fetching fresh sources (HN, GitHub, Product Hunt...)",
  ideator: "Generating candidate ideas",
  gap_analyst: "Finding unmet problems in the evidence",
  skeptic: "Challenging each idea and dropping weak ones",
  critic: "Checking every claim against its cited evidence",
  evidence: "Retrieving supporting evidence",
  estimate: "Estimating effort in hours",
  scorers: "Scoring six dimensions",
  verdict: "Applying hard gates and weights",
  stability: "Perturbing weights to test stability",
  persist: "Saving the verdict as a new version",
};

const VALIDATE_ORDER = ["intake", "evidence", "estimate", "scorers", "critic", "verdict", "stability", "persist"];
const DISCOVER_ORDER = [
  "niche_analysis",
  "scouting",
  "ideator",
  "gap_analyst",
  "skeptic",
  "critic",
  "evidence",
  "estimate",
  "scorers",
  "verdict",
  "persist",
];
const ALL_ORDER = [
  "intake",
  "niche_analysis",
  "scouting",
  "ideator",
  "gap_analyst",
  "skeptic",
  "evidence",
  "estimate",
  "scorers",
  "critic",
  "verdict",
  "stability",
  "persist",
];

export type StageState = "done" | "active" | "pending";

export interface StageStep {
  stage: string;
  label: string;
  state: StageState;
}

/** Derive a stepper from observed events: the latest stage seen is active (unless the run ended). */
export function buildStageSteps(workflow: Run["workflow"] | undefined, events: RunEvent[], finished: boolean): StageStep[] {
  const base = workflow === "discover" ? DISCOVER_ORDER : VALIDATE_ORDER;
  const seen: string[] = [];
  for (const e of events) if (e.stage && !seen.includes(e.stage)) seen.push(e.stage);
  const ordered = ALL_ORDER.filter((s) => base.includes(s) || seen.includes(s));
  const extra = seen.filter((s) => !ordered.includes(s));
  const stages = [...ordered, ...extra].filter((s) => !finished || seen.includes(s));
  const lastSeen = seen.length ? seen[seen.length - 1] : undefined;
  const lastIdx = lastSeen ? stages.indexOf(lastSeen) : -1;
  return stages.map((stage, i) => {
    let state: StageState = "pending";
    if (seen.includes(stage)) state = "done";
    if (!finished && i === lastIdx) state = "active";
    if (finished && seen.includes(stage)) state = "done";
    if (!seen.includes(stage) && i < lastIdx) state = "pending"; // skipped stage, shown muted
    return { stage, label: STAGE_LABELS[stage] ?? stage.replace(/_/g, " "), state };
  });
}

export const STATUS_LABELS: Record<string, string> = {
  running: "Running",
  waiting_clarification: "Needs your answer",
  waiting_approval: "Needs your approval",
  completed: "Completed",
  failed: "Failed",
  declined: "Declined",
  cancelled: "Cancelled",
};
