import type { EvidenceItem, Run, RunEvent, ValidateResult, Verdict } from "../api";

export class MockEventSource {
  static instances: MockEventSource[] = [];
  static reset() {
    MockEventSource.instances = [];
  }
  static get last() {
    return MockEventSource.instances[MockEventSource.instances.length - 1];
  }
  onopen: (() => void) | null = null;
  onmessage: ((m: MessageEvent) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  listeners = new Map<string, Array<(m: MessageEvent) => void>>();
  constructor(public url: string) {
    MockEventSource.instances.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  addEventListener(type: string, cb: (m: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), cb]);
  }
  close() {
    this.closed = true;
  }
  /** Emit as a named SSE event (event: <type>). */
  emit(ev: RunEvent) {
    const msg = { data: JSON.stringify(ev) } as MessageEvent;
    const named = this.listeners.get(ev.type);
    if (named?.length) named.forEach((cb) => cb(msg));
    else this.onmessage?.(msg);
  }
  fail() {
    this.onerror?.();
  }
}

export const ev = (seq: number, type: RunEvent["type"], extra: Partial<RunEvent> = {}): RunEvent => ({
  seq,
  ts: new Date(Date.UTC(2026, 0, 1, 0, 0, seq)).toISOString(),
  type,
  message: `event ${seq}`,
  total_cost_usd: 0.01 * seq,
  budget_usd: 0.25,
  ...extra,
});

export const baseRun = (over: Partial<Run> = {}): Run => ({
  run_id: "run_1",
  workflow: "validate",
  status: "running",
  cost_usd: 0,
  budget_usd: 0.25,
  started_at: new Date(Date.UTC(2026, 0, 1, 0, 0, 0)).toISOString(),
  events: [],
  ...over,
});

export const EVIDENCE: EvidenceItem[] = [
  {
    evidence_id: "card_1#c0",
    card_id: "card_1",
    quote: "Students struggle to find study partners.",
    source: "hackernews",
    url: "https://news.ycombinator.com/item?id=1",
    retrieved_at: "2026-01-01T00:00:00Z",
  },
];

export const DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"];

export const verdict = (over: Partial<Verdict> = {}): Verdict => ({
  idea_id: "idea_1",
  version: 1,
  run_id: "run_1",
  verdict: "PIVOT",
  stability: "BORDERLINE",
  score: 61.2,
  confidence: 0.74,
  gates: { evidence: "pass", feasibility: "pass", risk: "fail", duplicate: "pass", failure_reasons: { risk: "Handles minors' data without consent flow." } },
  weights: { demand_pain: 15, competition: 15, differentiation: 15, feasibility: 25, risk: 10, learning: 20 },
  thresholds: { go: 70, pivot: 50 },
  scores: DIMS.map((d, i) => ({
    dimension: d,
    score: 2 + i * 0.4,
    confidence: 0.8,
    evidence_ids: i === 0 ? ["card_1#c0"] : [],
    reason: `${d} reason text`,
    rubric_version: `${d}@v3`,
    model: "scorer-lora@v2",
  })),
  weakest_dimension: "demand_pain",
  what_would_make_go: [{ change: "Raise demand from 2.0 to 3.0", dimension: "demand_pain", delta: 1, new_score: 72.1, new_verdict: "GO" }],
  sensitivity: { runs: 20, flipped: 4, flip_details: ["Weight +20% on risk flips PIVOT to NO-GO"] },
  versions: { engine: "verdict@1.4" },
  reason: "Promising but risky.",
  ...over,
});

export const result = (over: Partial<ValidateResult> = {}): ValidateResult => ({
  ...verdict(),
  title: "Study matcher",
  idea_text: "Match students into study groups.",
  evidence: EVIDENCE,
  estimated_hours: 96,
  ...over,
});
