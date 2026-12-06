import { getApiBaseUrl } from "../lib/config";
import { request, tokenStore } from "./client";
import type {
  AgentOps,
  AuthResponse,
  ChallengeResult,
  CompareResult,
  GoalWeights,
  IdeaSummary,
  IdeaVersion,
  KbSystem,
  Me,
  Registry,
  Run,
  ScoutResult,
  StartRunResponse,
  StudentProfile,
  SystemStatus,
  TraceRecord,
  Verdict,
} from "./types";

export * from "./types";
export { ApiError, errorMessage, tokenStore, setUnauthorizedHandler } from "./client";

const enc = encodeURIComponent;

/** The single, mock-friendly API surface. Tests can `vi.spyOn(api, "...")` or stub `fetch`. */
export const api = {
  // auth
  register: (email: string, password: string) =>
    request<AuthResponse>("/auth/register", { method: "POST", body: { email, password }, auth: false }),
  login: (email: string, password: string) =>
    request<AuthResponse>("/auth/login", { method: "POST", body: { email, password }, auth: false }),
  me: (token?: string) => request<Me>("/auth/me", { token }),

  // profile
  getProfile: () => request<StudentProfile>("/profile"),
  updateProfile: (p: StudentProfile) => request<StudentProfile>("/profile", { method: "PUT", body: p }),
  getGoalWeights: () => request<GoalWeights>("/profile/weights"),

  // runs
  discover: (niche_wish?: string) =>
    request<StartRunResponse>("/discover", { method: "POST", body: niche_wish ? { niche_wish } : {} }),
  validate: (title: string, idea_text: string, idea_id?: string) =>
    request<StartRunResponse>("/validate", {
      method: "POST",
      body: idea_id ? { title, idea_text, idea_id } : { title, idea_text },
    }),
  getRun: (runId: string) => request<Run>(`/runs/${enc(runId)}`),
  answerRun: (runId: string, answer: string) =>
    request<unknown>(`/runs/${enc(runId)}/answer`, { method: "POST", body: { answer } }),
  approveRun: (runId: string, approved: boolean) =>
    request<unknown>(`/runs/${enc(runId)}/approve`, { method: "POST", body: { approved } }),
  cancelRun: (runId: string) => request<unknown>(`/runs/${enc(runId)}/cancel`, { method: "POST" }),
  /** EventSource cannot set headers, so the token travels as a query parameter. */
  runEventsUrl: (runId: string) => {
    const token = tokenStore.get();
    const q = token ? `?token=${enc(token)}` : "";
    return `${getApiBaseUrl()}/runs/${enc(runId)}/events${q}`;
  },

  // ideas
  listIdeas: () => request<IdeaSummary[]>("/ideas"),
  ideaVersions: (id: string) => request<IdeaVersion[]>(`/ideas/${enc(id)}/versions`),
  compare: (a: string, b: string) => request<CompareResult>(`/compare?a=${enc(a)}&b=${enc(b)}`),
  challenge: (id: string, claim_text: string, dimension: string) =>
    request<ChallengeResult>(`/ideas/${enc(id)}/challenge`, { method: "POST", body: { claim_text, dimension } }),
  whatIf: (id: string, p: { change: string; dimension?: string | null; delta: number }) =>
    request<{ verdict: Verdict; note?: string | null; requested_delta?: number; achieved_delta?: number }>(`/ideas/${enc(id)}/whatif`, {
      method: "POST",
      body: { change: p.change, dimension: p.dimension ?? undefined, delta: p.delta },
    }),

  // system
  systemStatus: () => request<SystemStatus>("/system/status", { auth: false }),
  systemKb: () => request<KbSystem>("/system/kb"),
  systemAgentOps: () => request<AgentOps>("/system/agentops"),
  runScout: (sources: string[], limit: number) =>
    request<ScoutResult>("/system/scout", { method: "POST", body: { sources, limit } }),
  runTrace: (runId: string) => request<TraceRecord[]>(`/system/runs/${enc(runId)}/trace`),
  registry: () => request<Registry>("/system/prompts"),
};

export type Api = typeof api;
