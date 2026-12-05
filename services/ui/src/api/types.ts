/** Types mirroring the Ideon gateway API contract. */

export type VerdictLabel = "GO" | "PIVOT" | "NO-GO" | "INSUFFICIENT_EVIDENCE";
export type Stability = "STABLE" | "BORDERLINE";
export type GateStatus = "pass" | "fail";
export type GateName = "evidence" | "feasibility" | "risk" | "duplicate";
export type Compute = "laptop" | "free_gpu" | "paid";
export type Goal = "startup" | "portfolio" | "course_project";

export const DIMENSIONS = [
  "demand_pain",
  "competition",
  "differentiation",
  "feasibility",
  "risk",
  "learning",
] as const;
export type DimensionName = (typeof DIMENSIONS)[number];

export interface AuthResponse {
  user_id: string;
  access_token: string;
  token_type?: string;
}

export interface Me {
  user_id: string;
  email: string;
}

export interface StudentProfile {
  user_id?: string;
  skills: string[];
  hours_per_week: number;
  weeks_available: number;
  team_size: number;
  compute: Compute;
  goal: Goal;
  interests: string[];
  profile_version?: number;
}

export interface GoalWeights {
  goal: Goal;
  weights: Record<string, number>;
}

export interface DimensionScore {
  dimension: string;
  score: number;
  confidence: number;
  evidence_ids: string[];
  reason: string;
  rubric_version?: string;
  model?: string;
  abstained?: boolean;
  features?: Record<string, unknown>;
}

export interface WhatIfProposal {
  change: string;
  dimension?: string | null;
  delta: number;
  new_score: number;
  new_verdict: VerdictLabel;
}

export interface Gates {
  evidence: GateStatus;
  feasibility: GateStatus;
  risk: GateStatus;
  duplicate: GateStatus;
  failure_reasons?: Record<string, string>;
}

export interface Sensitivity {
  runs: number;
  flipped: number;
  flip_details?: string[];
}

export interface Verdict {
  idea_id: string;
  version: number;
  run_id: string;
  verdict: VerdictLabel;
  stability: Stability;
  score: number;
  confidence: number;
  gates: Gates;
  weights: Record<string, number>;
  thresholds?: Record<string, number>;
  scores: DimensionScore[];
  weakest_dimension?: string | null;
  what_would_make_go: WhatIfProposal[];
  sensitivity: Sensitivity;
  versions?: Record<string, string>;
  reason?: string;
}

export interface EvidenceItem {
  evidence_id: string;
  card_id: string;
  quote: string;
  source: string;
  url: string;
  retrieved_at?: string;
  score?: number | null;
}

export type ValidateResult = Verdict & {
  title?: string;
  idea_text?: string;
  evidence?: EvidenceItem[];
  estimated_hours?: number;
  risk_blocker?: string | null;
  duplicate_product?: string | null;
};

export interface Niche {
  name: string;
  size: number;
  trend_slope: number;
  trend_status: "rising" | "flat" | "saturated" | string;
  monthly_series?: Array<{ month: string; mentions: number }>;
  gaps?: Array<{ card_id: string; evidence_id: string; problem: string }>;
}

export interface DiscoverIdea {
  idea_id: string;
  title: string;
  text: string;
  evidence_ids?: string[];
  estimated_hours?: number;
  debate_log?: Array<string | { agent?: string; role?: string; message?: string; text?: string; dropped?: boolean; reason?: string }>;
  verdict: Verdict;
}

export interface DiscoverResult {
  niches: Niche[];
  ideas: DiscoverIdea[];
}

export type RunStatus =
  | "running"
  | "waiting_clarification"
  | "waiting_approval"
  | "completed"
  | "failed"
  | "declined"
  | "cancelled";

export const TERMINAL_STATUSES: RunStatus[] = ["completed", "failed", "declined", "cancelled"];
export const isTerminal = (s?: RunStatus | string) => !!s && (TERMINAL_STATUSES as string[]).includes(s);

export type EventType =
  | "stage"
  | "tool_call"
  | "llm_call"
  | "decision"
  | "clarify"
  | "approval"
  | "result"
  | "error"
  | "done";

export type StageName =
  | "intake"
  | "niche_analysis"
  | "scouting"
  | "ideator"
  | "gap_analyst"
  | "skeptic"
  | "critic"
  | "evidence"
  | "estimate"
  | "scorers"
  | "verdict"
  | "stability"
  | "persist";

export interface RunEvent {
  seq: number;
  ts: string;
  type: EventType;
  stage?: StageName | string;
  agent?: string;
  message: string;
  tool?: string;
  model?: string;
  tokens_in?: number;
  tokens_out?: number;
  latency_ms?: number;
  cost_usd?: number;
  total_cost_usd: number;
  budget_usd: number;
  cache_hit?: boolean;
  payload?: Record<string, unknown>;
}

export interface PendingApproval {
  action: string;
  estimated_cost_usd: number;
  reason: string;
}

export interface ClarifyingQuestion {
  question_id: string;
  question: string;
  why?: string;
  options?: string[];
}

export interface Run {
  run_id: string;
  workflow: "discover" | "validate";
  status: RunStatus;
  cost_usd: number;
  budget_usd: number;
  started_at: string;
  finished_at?: string | null;
  events: RunEvent[];
  pending_approval?: PendingApproval | null;
  clarifying_question?: ClarifyingQuestion | null;
  result?: ValidateResult | DiscoverResult | null;
  error?: string | null;
}

export interface StartRunResponse {
  run_id: string;
  status: RunStatus;
  cache_hit?: boolean;
  result?: ValidateResult;
}

export interface IdeaSummary {
  id: string;
  title: string;
  source: "own" | "generated" | string;
  created_at: string;
  latest_version: number;
  latest_verdict?: Verdict | null;
}

export interface IdeaVersion {
  version: number;
  text: string;
  created_at: string;
  verdict: Verdict | null;
  change?: string | null;
}

export interface CompareSide {
  id: string;
  title: string;
  version: number;
  verdict: Verdict;
}

export interface CompareResult {
  idea_a: CompareSide;
  idea_b: CompareSide;
  dimensions: Array<{ dimension: string; a: number; b: number; delta: number }>;
}

export interface ChallengeResult {
  outcome: "defended" | "removed";
  supported: boolean;
  reason: string;
  verified_evidence_ids: string[];
  verdict: Verdict;
}

export interface ServiceHealth {
  name: string;
  status: "ok" | "degraded" | "down";
  latency_ms?: number;
  url?: string;
  error?: string;
}

export interface SystemStatus {
  services: ServiceHealth[];
  cache_hits: number;
  cache_misses: number;
}

export interface KbStats {
  total_cards?: number;
  total_chunks?: number;
  by_source?: Record<string, number>;
  ingestion_runs?: number;
  freshness_ratio?: number;
  niches_covered?: number;
  last_ingest_at?: string | null;
}

export interface KbSystem {
  stats: KbStats;
  niches: Niche[];
}

export interface AgentOps {
  total_runs: number;
  total_steps: number;
  cost_per_verdict_usd: number;
  avg_latency_ms: number;
  cache_hit_rate: number;
  errors: number;
  fallbacks?: number;
  approvals?: number;
  blocked_injections?: number;
  agent_avg_latency_ms: Record<string, number>;
  latest_drift?: Record<string, unknown> | null;
}

export interface ScoutResult {
  fetched: number;
  ingested: number;
  errors: Record<string, string>;
}

export interface TraceRecord {
  run_id: string;
  step_id: number;
  parent_step?: number | null;
  agent: string;
  kind: "tool_call" | "llm_call" | "decision" | string;
  tool?: string | null;
  input?: unknown;
  output?: unknown;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number;
  latency_ms?: number;
  retries?: number;
  model?: string | null;
  cache_hit?: boolean;
  error?: string | null;
  ts?: string;
}

export interface Registry {
  prompts: Array<{ name: string; version: string; sha: string }>;
  rubrics: Array<{ name: string; version: string; sha: string }>;
}
