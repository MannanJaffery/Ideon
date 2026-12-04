export interface DimensionScore {
  dimension: string;
  score: number;
  confidence: number;
  evidence_ids: string[];
  reason: string;
  rubric_version: string;
  model: string;
  abstained?: boolean;
}

export interface WhatIfProposal {
  change: string;
  dimension?: string;
  delta: number;
  new_score: number;
  new_verdict: string;
}

export interface VerdictResult {
  idea_id: string;
  version: number;
  run_id: string;
  verdict: "GO" | "PIVOT" | "NO-GO" | "INSUFFICIENT_EVIDENCE";
  stability: "STABLE" | "BORDERLINE";
  score: number;
  confidence: number;
  gates: {
    evidence: "pass" | "fail";
    feasibility: "pass" | "fail";
    risk: "pass" | "fail";
    duplicate: "pass" | "fail";
    failure_reasons?: Record<string, string>;
  };
  weights: Record<string, number>;
  scores: DimensionScore[];
  weakest_dimension?: string;
  what_would_make_go: WhatIfProposal[];
  sensitivity: { runs: number; flipped: number; flip_details?: string[] };
  reason?: string;
}

export interface StudentProfile {
  user_id?: string;
  skills: string[];
  hours_per_week: number;
  weeks_available: number;
  team_size: number;
  compute: "laptop" | "free_gpu" | "paid";
  goal: "startup" | "portfolio" | "course_project";
  interests: string[];
  profile_version?: number;
}

export interface ServiceHealth {
  name: string;
  status: "ok" | "degraded" | "down";
  latency_ms: number;
  url?: string;
  error?: string;
}

export interface SystemStatusResponse {
  services: ServiceHealth[];
  cache_hits: number;
  cache_misses: number;
}

export interface KbSystemResponse {
  stats: {
    total_cards?: number;
    total_chunks?: number;
    by_source?: Record<string, number>;
    ingestion_runs?: number;
  };
  niches: Array<{
    name: string;
    size: number;
    trend_slope: number;
    trend_status: string;
  }>;
}

export interface AgentOpsDashboard {
  total_runs: number;
  total_steps: number;
  cost_per_verdict_usd: number;
  avg_latency_ms: number;
  cache_hit_rate: number;
  errors: number;
  agent_avg_latency_ms: Record<string, number>;
}

declare global {
  interface Window {
    __IDEON_CONFIG__?: { API_BASE_URL?: string };
  }
}

export function getApiBaseUrl(): string {
  return window.__IDEON_CONFIG__?.API_BASE_URL || import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
}

async function apiFetch<T>(path: string, options: RequestInit = {}, token?: string): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const resp = await fetch(`${getApiBaseUrl()}${path}`, { ...options, headers });
  if (!resp.ok) {
    const err = await resp.text();
    throw new Error(err || `HTTP ${resp.status}`);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  register: (email: string, password: string) =>
    apiFetch<{ user_id: string; access_token: string }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  login: (email: string, password: string) =>
    apiFetch<{ user_id: string; access_token: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  getProfile: (token: string) => apiFetch<StudentProfile>("/profile", {}, token),
  updateProfile: (token: string, profile: StudentProfile) =>
    apiFetch<StudentProfile>("/profile", { method: "PUT", body: JSON.stringify(profile) }, token),
  discover: (token: string, niche_wish: string) =>
    apiFetch<{ run_id: string; result?: { ideas: Array<{ idea_id: string; title: string; text: string; evidence_ids?: string[] }> } }>(
      "/discover",
      { method: "POST", body: JSON.stringify({ niche_wish }) },
      token
    ),
  validate: (token: string, title: string, idea_text: string) =>
    apiFetch<{
      run_id: string;
      cache_hit?: boolean;
      pending_approval?: { action: string; estimated_cost_usd: number; reason: string };
      result?: VerdictResult;
    }>("/validate", { method: "POST", body: JSON.stringify({ title, idea_text }) }, token),
  getRun: (token: string, run_id: string) =>
    apiFetch<{
      run_id: string;
      status: string;
      cost_usd: number;
      events: Array<{ step_id: number; agent: string; kind: string; tool?: string; cost_usd: number }>;
      result?: VerdictResult;
    }>(`/runs/${run_id}`, {}, token),
  approveRun: (token: string, run_id: string, approved: boolean) =>
    apiFetch<{ run_id: string; status: string; result?: VerdictResult }>(
      `/runs/${run_id}/approve`,
      { method: "POST", body: JSON.stringify({ approved }) },
      token
    ),
  challenge: (token: string, idea_id: string, claim_text: string, dimension: string) =>
    apiFetch<{ supported: boolean; verdict: VerdictResult }>(
      `/ideas/${idea_id}/challenge`,
      { method: "POST", body: JSON.stringify({ claim_text, dimension }) },
      token
    ),
  whatIf: (token: string, idea_id: string, proposal: WhatIfProposal) =>
    apiFetch<{ verdict: VerdictResult }>(
      `/ideas/${idea_id}/whatif`,
      { method: "POST", body: JSON.stringify(proposal) },
      token
    ),
  listIdeas: (token: string) =>
    apiFetch<Array<{ id: string; title: string; latest_version: number; latest_verdict?: VerdictResult }>>(
      "/ideas",
      {},
      token
    ),
  getSystemStatus: () => apiFetch<SystemStatusResponse>("/system/status"),
  getKb: () => apiFetch<KbSystemResponse>("/system/kb"),
  getAgentOps: () => apiFetch<AgentOpsDashboard>("/system/agentops"),
  triggerScout: (sources: string[], limit = 10) =>
    apiFetch<{ fetched: number; ingested: number; errors: Record<string, string> }>("/system/scout", {
      method: "POST",
      body: JSON.stringify({ sources, limit }),
    }),
};
