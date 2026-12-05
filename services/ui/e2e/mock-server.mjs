// Mock Ideon gateway implementing docs/api contract (auth, profile, async runs + SSE, ideas, compare, system).
// Zero dependencies: `node e2e/mock-server.mjs` (PORT=8787, MOCK_SPEED=1 by default; higher is faster).
//
// Scenario keywords inside a validated idea's title/description:
//   [cache]        -> immediate cache hit
//   [clarify]      -> run pauses with a clarifying question
//   [approve]      -> run pauses for an expensive-search approval
//   [fail]         -> run fails mid-way
//   [insufficient] -> INSUFFICIENT_EVIDENCE verdict
//   [slow]         -> slower events (useful for cancel tests)
import http from "node:http";
import { randomUUID } from "node:crypto";

const PORT = Number(process.env.PORT || 8787);
const SPEED = Number(process.env.MOCK_SPEED || 1);
const DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"];
const GOAL_WEIGHTS = {
  startup: { demand_pain: 25, competition: 20, differentiation: 20, feasibility: 15, risk: 10, learning: 10 },
  portfolio: { demand_pain: 15, competition: 15, differentiation: 15, feasibility: 25, risk: 10, learning: 20 },
  course_project: { demand_pain: 10, competition: 10, differentiation: 10, feasibility: 30, risk: 10, learning: 30 },
};
const THRESHOLDS = { go: 70, pivot: 50 };
const EVIDENCE = [
  ["card_101#c0", "card_101", "hackernews", "https://news.ycombinator.com/item?id=39000001", "Ask HN: how do you find reliable study partners at university? Everything ends up in noisy group chats."],
  ["card_102#c1", "card_102", "reddit", "https://www.reddit.com/r/college/comments/abc123/study_group_pain/", "I spent three weeks looking for a study group and gave up. Nothing matches by schedule and course."],
  ["card_103#c0", "card_103", "producthunt", "https://www.producthunt.com/posts/studybuddy", "StudyBuddy launched with 400 upvotes but only supports one-to-one pairing."],
  ["card_104#c2", "card_104", "github", "https://github.com/example/study-matcher", "Open source study matcher prototype, 120 stars, last commit 14 months ago."],
  ["card_105#c0", "card_105", "yc", "https://www.ycombinator.com/companies/example-edtech", "EdTech startup raised seed funding to connect students with tutors."],
].map(([evidence_id, card_id, source, url, quote]) => ({ evidence_id, card_id, source, url, quote, retrieved_at: new Date().toISOString(), score: 0.82 }));

const users = new Map(); // email -> {id, email, password}
const profiles = new Map(); // id -> profile
const ideas = new Map(); // id -> {id,user,title,source,created_at,versions:[{version,text,created_at,verdict,change}]}
const runs = new Map();
const idemCache = new Map(); // normalized text -> result

const sleep = (ms) => new Promise((r) => setTimeout(r, ms / SPEED));
const now = () => new Date().toISOString();
const round = (n, d = 1) => Math.round(n * 10 ** d) / 10 ** d;
const hash = (s) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);

function json(res, status, body) {
  res.writeHead(status, { "content-type": "application/json", ...cors });
  res.end(JSON.stringify(body));
}
const cors = {
  "access-control-allow-origin": "*",
  "access-control-allow-headers": "authorization,content-type",
  "access-control-allow-methods": "GET,POST,PUT,DELETE,OPTIONS",
};
const err = (res, status, detail) => json(res, status, { detail });

function userFrom(req, url) {
  const h = req.headers.authorization || "";
  const t = h.startsWith("Bearer ") ? h.slice(7) : url.searchParams.get("token");
  if (!t || !t.startsWith("tok_")) return null;
  const id = t.slice(4);
  for (const u of users.values()) if (u.id === id) return u;
  return null;
}
const newProfile = () => ({
  skills: [], hours_per_week: 10, weeks_available: 8, team_size: 1, compute: "laptop", goal: "portfolio", interests: [], profile_version: 1,
});

// ---------- verdict synthesis ----------
function makeVerdict({ ideaId, version, runId, text, weights, boost = {}, penalty = {}, insufficient = false, override = null }) {
  const h = hash(text);
  const scores = DIMS.map((d, i) => {
    const base = 1.8 + (((h >>> (i * 3)) % 20) / 10); // 1.8..3.7
    const s = Math.min(5, Math.max(0, override ? override[d] : base + (boost[d] || 0) - (penalty[d] || 0)));
    return {
      dimension: d,
      score: insufficient ? 0 : round(s, 1),
      confidence: insufficient ? 0.2 : round(0.65 + ((h >>> i) % 30) / 100, 2),
      evidence_ids: insufficient ? [] : EVIDENCE.slice(0, 1 + ((h + i) % 3)).map((e) => e.evidence_id),
      reason: insufficient
        ? "Scorer abstained: no relevant evidence retrieved."
        : `${d.replace("_", " ")} looks ${s >= 3.5 ? "strong" : s >= 2.5 ? "moderate" : "weak"} based on the retrieved posts and competitor pages.`,
      rubric_version: `${d}@v3`,
      model: "scorer-lora@v2",
      abstained: insufficient,
    };
  });
  const wsum = Object.values(weights).reduce((a, b) => a + b, 0);
  const score = insufficient ? 0 : round(scores.reduce((a, s) => a + (weights[s.dimension] * s.score) / 5, 0) / wsum * 100, 1);
  const verdict = insufficient ? "INSUFFICIENT_EVIDENCE" : score >= THRESHOLDS.go ? "GO" : score >= THRESHOLDS.pivot ? "PIVOT" : "NO-GO";
  const weakest = [...scores].sort((a, b) => a.score - b.score)[0];
  const proposals = insufficient
    ? []
    : [...scores]
        .sort((a, b) => a.score - b.score)
        .slice(0, 2)
        .map((s) => {
          const delta = 1;
          const newScore = round(score + ((weights[s.dimension] * delta) / 5 / wsum) * 100, 1);
          return {
            change: `Raise ${s.dimension.replace("_", " ")} from ${s.score.toFixed(1)} to ${(s.score + delta).toFixed(1)} (e.g. narrow the target segment)`,
            dimension: s.dimension,
            delta,
            new_score: newScore,
            new_verdict: newScore >= THRESHOLDS.go ? "GO" : newScore >= THRESHOLDS.pivot ? "PIVOT" : "NO-GO",
          };
        });
  const borderline = !insufficient && Math.abs(score - THRESHOLDS.go) < 6 || Math.abs(score - THRESHOLDS.pivot) < 4;
  return {
    idea_id: ideaId,
    version,
    run_id: runId,
    verdict,
    stability: borderline ? "BORDERLINE" : "STABLE",
    score,
    confidence: insufficient ? 0.2 : round(scores.reduce((a, s) => a + s.confidence, 0) / scores.length, 2),
    gates: {
      evidence: insufficient ? "fail" : "pass",
      feasibility: "pass",
      risk: "pass",
      duplicate: "pass",
      failure_reasons: insufficient ? { evidence: "Only 1 independent source found; at least 3 are required." } : {},
    },
    weights,
    thresholds: THRESHOLDS,
    scores,
    weakest_dimension: insufficient ? null : weakest.dimension,
    what_would_make_go: verdict === "GO" ? [] : proposals,
    sensitivity: {
      runs: 20,
      flipped: borderline ? 4 : 0,
      flip_details: borderline ? ["Differentiation weight +20% flips PIVOT to GO", "Competition score -1 flips GO to PIVOT"] : [],
    },
    versions: { engine: "verdict@1.4", rubrics: "v3", profile_weights: "v2" },
    reason: insufficient
      ? "The knowledge base returned too few independent sources for this idea, so Ideon abstains."
      : `${verdict === "GO" ? "Strong overall" : verdict === "PIVOT" ? "Promising but needs a sharper angle" : "Weak on key dimensions"}; weakest dimension is ${weakest.dimension.replace("_", " ")}.`,
  };
}

function saveIdea(user, { id, title, text, source, verdict, change }) {
  let idea = ideas.get(id);
  if (!idea) {
    idea = { id, user: user.id, title, source, created_at: now(), versions: [] };
    ideas.set(id, idea);
  }
  idea.versions.push({ version: verdict.version, text, created_at: now(), verdict, change: change ?? null });
  return idea;
}

// ---------- run engine ----------
function createRun(user, workflow) {
  const run = {
    run_id: `run_${randomUUID().slice(0, 8)}`, user: user.id, workflow, status: "running", cost_usd: 0, budget_usd: 0.25,
    started_at: now(), finished_at: null, events: [], pending_approval: null, clarifying_question: null, result: null, error: null,
    listeners: new Set(), waiters: {},
  };
  runs.set(run.run_id, run);
  return run;
}
function emit(run, type, p = {}) {
  const cost = p.cost_usd || 0;
  run.cost_usd = round(run.cost_usd + cost, 4);
  const ev = { seq: run.events.length + 1, ts: now(), type, message: "", total_cost_usd: run.cost_usd, budget_usd: run.budget_usd, ...p };
  run.events.push(ev);
  for (const l of run.listeners) l(ev);
  return ev;
}
function finish(run, status) {
  run.status = status;
  run.finished_at = now();
  emit(run, "done", { message: `Run ${status}` });
}
const publicRun = (run) => {
  const { listeners, waiters, user, ...rest } = run;
  return rest;
};
function waitFor(run, key) {
  return new Promise((resolve) => (run.waiters[key] = resolve));
}
const alive = (run) => run.status !== "cancelled";

async function step(run, ms, type, p) {
  await sleep(run.slow ? ms * 4 : ms);
  if (!alive(run)) throw new Error("cancelled");
  return emit(run, type, p);
}

async function runValidate(run, user, { title, text, ideaId, weights, version = 1 }) {
  const kw = (k) => `${title} ${text}`.includes(k);
  run.slow = kw("[slow]");
  try {
    await step(run, 250, "stage", { stage: "intake", agent: "intake", message: "Reading your idea and profile" });
    if (kw("[clarify]")) {
      run.clarifying_question = { question_id: "q1", question: "Who is the primary user: first-year or final-year students?", why: "Demand and competition differ a lot by cohort.", options: ["First-year students", "Final-year students", "Both"] };
      run.status = "waiting_clarification";
      emit(run, "clarify", { stage: "intake", agent: "intake", message: run.clarifying_question.question });
      const answer = await waitFor(run, "answer");
      if (!alive(run)) throw new Error("cancelled");
      run.clarifying_question = null;
      run.status = "running";
      emit(run, "decision", { stage: "intake", agent: "intake", message: `Clarification received: ${answer}` });
    }
    await step(run, 250, "stage", { stage: "evidence", agent: "retriever", message: "Retrieving supporting evidence" });
    await step(run, 300, "tool_call", { stage: "evidence", agent: "retriever", tool: "kb.search", latency_ms: 142, message: "Searched knowledge base: 5 relevant chunks", payload: { query: title, hits: 5 } });
    await step(run, 200, "tool_call", { stage: "evidence", agent: "retriever", tool: "kb.search", latency_ms: 3, cache_hit: true, message: "Served similar query from cache", payload: { query: `${title} competitors` } });
    if (kw("[approve]")) {
      run.pending_approval = { action: "Deep web scouting (3 sources)", estimated_cost_usd: 0.08, reason: "Only 2 evidence items found in the knowledge base; a deeper search could raise confidence." };
      run.status = "waiting_approval";
      emit(run, "approval", { stage: "scouting", agent: "orchestrator", message: `Approval needed: ${run.pending_approval.action}` });
      const approved = await waitFor(run, "approve");
      if (!alive(run)) throw new Error("cancelled");
      run.pending_approval = null;
      if (!approved) {
        emit(run, "decision", { stage: "scouting", agent: "orchestrator", message: "Deep search declined by user" });
        return finish(run, "declined");
      }
      run.status = "running";
      await step(run, 300, "tool_call", { stage: "scouting", agent: "scout", tool: "hn.search", latency_ms: 480, cost_usd: 0.021, message: "Fetched 14 fresh posts" });
    }
    await step(run, 250, "stage", { stage: "estimate", agent: "estimator", message: "Estimating effort" });
    await step(run, 350, "llm_call", { stage: "estimate", agent: "estimator", model: "gpt-4o-mini", tokens_in: 812, tokens_out: 96, latency_ms: 1180, cost_usd: 0.0012, message: "Estimated 96 hours of effort" });
    await step(run, 250, "stage", { stage: "scorers", agent: "scorers", message: "Scoring six dimensions" });
    for (const [i, d] of DIMS.entries()) {
      await step(run, 220, "llm_call", { stage: "scorers", agent: `${d}_scorer`, model: "scorer-lora@v2", tokens_in: 600 + i * 20, tokens_out: 70, latency_ms: 420 + i * 30, cost_usd: 0.0006, cache_hit: i === 4, message: `${d.replace("_", " ")} scored` });
    }
    if (kw("[fail]")) {
      await step(run, 300, "error", { stage: "critic", agent: "critic", message: "Critic model timed out after 3 retries" });
      run.error = "The critic agent timed out. No verdict was saved.";
      return finish(run, "failed");
    }
    await step(run, 250, "stage", { stage: "critic", agent: "critic", message: "Verifying claims against evidence" });
    await step(run, 300, "llm_call", { stage: "critic", agent: "critic", model: "gpt-4o-mini", tokens_in: 1400, tokens_out: 120, latency_ms: 1320, cost_usd: 0.0021, message: "6 of 6 claims supported" });
    await step(run, 250, "stage", { stage: "verdict", agent: "verdict_engine", message: "Applying hard gates and weights" });
    const verdict = makeVerdict({ ideaId, version, runId: run.run_id, text, weights, insufficient: kw("[insufficient]") });
    await step(run, 250, "decision", { stage: "verdict", agent: "verdict_engine", message: `Verdict: ${verdict.verdict} (${verdict.score})` });
    await step(run, 250, "decision", { stage: "stability", agent: "verdict_engine", message: `${verdict.sensitivity.runs} perturbation runs, ${verdict.sensitivity.flipped} flipped` });
    await step(run, 200, "stage", { stage: "persist", agent: "gateway", message: "Saved as version 1" });
    saveIdea(user, { id: ideaId, title, text, source: "own", verdict });
    const result = { ...verdict, title, idea_text: text, evidence: EVIDENCE, estimated_hours: 96, risk_blocker: null, duplicate_product: null };
    idemCache.set(`${user.id}|${title}|${text}`, result);
    run.result = result;
    emit(run, "result", { message: `Verdict ${verdict.verdict}` });
    finish(run, "completed");
  } catch (e) {
    if (e.message === "cancelled") emit(run, "done", { message: "Run cancelled" });
    else { run.error = String(e); finish(run, "failed"); }
  }
}

async function runDiscover(run, user, { wish, weights }) {
  try {
    await step(run, 250, "stage", { stage: "niche_analysis", agent: "niche_analyst", message: wish ? `Analysing niche: ${wish}` : "Analysing niches from your interests" });
    await step(run, 300, "tool_call", { stage: "niche_analysis", agent: "niche_analyst", tool: "kb.trends", latency_ms: 88, message: "Computed trend slopes for 3 niches" });
    await step(run, 250, "stage", { stage: "scouting", agent: "scout", message: "Scouting fresh sources" });
    await step(run, 300, "tool_call", { stage: "scouting", agent: "scout", tool: "producthunt.fetch", latency_ms: 610, cost_usd: 0.004, message: "Fetched 9 launches" });
    await step(run, 250, "stage", { stage: "ideator", agent: "ideator", message: "Generating candidate ideas" });
    await step(run, 300, "llm_call", { stage: "ideator", agent: "ideator", model: "gpt-4o", tokens_in: 1900, tokens_out: 640, latency_ms: 2400, cost_usd: 0.012, message: "Generated 5 candidates" });
    await step(run, 250, "stage", { stage: "gap_analyst", agent: "gap_analyst", message: "Finding gaps" });
    await step(run, 300, "llm_call", { stage: "gap_analyst", agent: "gap_analyst", model: "gpt-4o-mini", tokens_in: 1100, tokens_out: 210, latency_ms: 900, cost_usd: 0.0018, cache_hit: true, message: "Mapped 4 unmet problems" });
    await step(run, 250, "stage", { stage: "skeptic", agent: "skeptic", message: "Challenging candidates" });
    await step(run, 300, "decision", { stage: "skeptic", agent: "skeptic", message: "Dropped 2 of 5: saturated market, duplicate of existing product" });
    await step(run, 250, "stage", { stage: "scorers", agent: "scorers", message: "Scoring survivors" });
    await step(run, 300, "llm_call", { stage: "scorers", agent: "scorers", model: "scorer-lora@v2", tokens_in: 3600, tokens_out: 420, latency_ms: 1500, cost_usd: 0.004, message: "Scored 3 ideas" });
    await step(run, 250, "stage", { stage: "verdict", agent: "verdict_engine", message: "Computing verdicts" });
    const seeds = [
      ["Campus lost-and-found with photo matching", "A mobile web app where students post found items and a vision model matches them to lost-item reports on campus."],
      ["Lab-report feedback assistant for first-year engineers", "Upload a draft lab report and get structured feedback against the course rubric before submitting."],
      ["Generic habit tracker with streaks", "A habit tracking app with streaks and reminders for everyone."],
    ];
    const out = [];
    for (const [i, [title, text]] of seeds.entries()) {
      const id = `idea_${randomUUID().slice(0, 6)}`;
      const verdict = makeVerdict({ ideaId: id, version: 1, runId: run.run_id, text, weights, boost: i === 0 ? { demand_pain: 1, feasibility: 1, learning: 1 } : i === 2 ? {} : { differentiation: 0.5 }, penalty: i === 2 ? { competition: 2, differentiation: 2, demand_pain: 1 } : {} });
      saveIdea(user, { id, title, text, source: "generated", verdict });
      out.push({
        idea_id: id, title, text, evidence_ids: verdict.scores[0].evidence_ids, estimated_hours: 60 + i * 40,
        debate_log: [
          { agent: "ideator", message: "Proposed idea with campus-first wedge." },
          { agent: "skeptic", message: i === 2 ? "Saturated category with dozens of free apps." : "Plausible; competitors are not student-specific." },
          ...(i === 2 ? [{ agent: "skeptic", dropped: true, message: "Flagged for drop.", reason: "Differentiation too low." }] : []),
        ],
        verdict,
      });
    }
    out.sort((a, b) => b.verdict.score - a.verdict.score);
    await step(run, 200, "stage", { stage: "persist", agent: "gateway", message: `Saved ${out.length} ideas to history` });
    const niches = [
      { name: "Education tools", size: 142, trend_slope: 0.34, trend_status: "rising", monthly_series: [12, 14, 15, 19, 24, 28].map((m, i) => ({ month: `2026-0${i + 1}`, mentions: m })), gaps: [] },
      { name: "Campus life", size: 77, trend_slope: 0.02, trend_status: "flat", monthly_series: [9, 10, 9, 11, 10, 10].map((m, i) => ({ month: `2026-0${i + 1}`, mentions: m })), gaps: [] },
      { name: "Habit apps", size: 311, trend_slope: -0.12, trend_status: "saturated", monthly_series: [40, 44, 41, 39, 36, 33].map((m, i) => ({ month: `2026-0${i + 1}`, mentions: m })), gaps: [] },
    ];
    run.result = { niches, ideas: out };
    emit(run, "result", { message: `Ranked ${out.length} ideas` });
    finish(run, "completed");
  } catch (e) {
    if (e.message === "cancelled") emit(run, "done", { message: "Run cancelled" });
    else { run.error = String(e); finish(run, "failed"); }
  }
}

// ---------- http ----------
async function readBody(req) {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const raw = Buffer.concat(chunks).toString();
  try { return raw ? JSON.parse(raw) : {}; } catch { return {}; }
}

function latestVerdict(idea) {
  return idea.versions[idea.versions.length - 1].verdict;
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://localhost:${PORT}`);
  const path = url.pathname;
  const method = req.method;
  if (method === "OPTIONS") { res.writeHead(204, cors); return res.end(); }
  try {
    if (path === "/health" || path === "/ready") return json(res, 200, { status: "ok" });
    const body = ["POST", "PUT"].includes(method) ? await readBody(req) : {};

    if (path === "/auth/register" && method === "POST") {
      const { email, password } = body;
      if (!email || !password || password.length < 8) return err(res, 422, [{ loc: ["body", "password"], msg: "String should have at least 8 characters" }]);
      if (users.has(email.toLowerCase())) return err(res, 409, "Email already registered");
      const u = { id: randomUUID().slice(0, 8), email: email.toLowerCase(), password };
      users.set(u.email, u);
      profiles.set(u.id, newProfile());
      return json(res, 200, { user_id: u.id, access_token: `tok_${u.id}`, token_type: "bearer" });
    }
    if (path === "/auth/login" && method === "POST") {
      const u = users.get(String(body.email || "").toLowerCase());
      if (!u || u.password !== body.password) return err(res, 401, "Invalid credentials");
      return json(res, 200, { user_id: u.id, access_token: `tok_${u.id}`, token_type: "bearer" });
    }
    if (path === "/system/status" || path === "/metrics") {
      return json(res, 200, {
        services: ["gateway", "orchestrator", "agents", "tool-layer", "kb", "scorer", "verdict", "scouts", "agentops"].map((name, i) => ({
          name, status: name === "scouts" ? "degraded" : "ok", latency_ms: 8 + i * 5, url: `http://${name}:8000`, ...(name === "scouts" ? { error: "slow upstream (HN API)" } : {}),
        })),
        cache_hits: 14, cache_misses: 31,
      });
    }

    const user = userFrom(req, url);
    if (!user) return err(res, 401, "Not authenticated");

    if (path === "/auth/me") return json(res, 200, { user_id: user.id, email: user.email });
    if (path === "/profile" && method === "GET") return json(res, 200, { user_id: user.id, ...profiles.get(user.id) });
    if (path === "/profile" && method === "PUT") {
      const prev = profiles.get(user.id);
      const next = { ...prev, ...body, profile_version: prev.profile_version + 1 };
      profiles.set(user.id, next);
      return json(res, 200, { user_id: user.id, ...next });
    }
    if (path === "/profile/weights") {
      const goal = profiles.get(user.id).goal;
      return json(res, 200, { goal, weights: GOAL_WEIGHTS[goal] });
    }
    const weights = () => GOAL_WEIGHTS[profiles.get(user.id).goal];

    if (path === "/discover" && method === "POST") {
      const run = createRun(user, "discover");
      runDiscover(run, user, { wish: body.niche_wish, weights: weights() });
      return json(res, 200, { run_id: run.run_id, status: "running" });
    }
    if (path === "/validate" && method === "POST") {
      const { title, idea_text } = body;
      if (!title || !idea_text) return err(res, 422, [{ loc: ["body", "title"], msg: "Field required" }]);
      const key = `${user.id}|${title}|${idea_text}`;
      if (`${title} ${idea_text}`.includes("[cache]") && idemCache.has(key)) {
        return json(res, 200, { run_id: `run_cached`, status: "completed", cache_hit: true, result: idemCache.get(key) });
      }
      if (`${title} ${idea_text}`.includes("[cache]")) {
        // first call primes the cache by running; second identical call is a cache hit
      }
      const run = createRun(user, "validate");
      const ideaId = `idea_${randomUUID().slice(0, 6)}`;
      runValidate(run, user, { title, text: idea_text, ideaId, weights: weights() });
      return json(res, 200, { run_id: run.run_id, status: "running", cache_hit: false });
    }

    let m;
    if ((m = path.match(/^\/runs\/([^/]+)(\/.*)?$/))) {
      const run = runs.get(m[1]);
      if (!run || run.user !== user.id) return err(res, 404, "Run not found");
      const sub = m[2] || "";
      if (sub === "" && method === "GET") return json(res, 200, publicRun(run));
      if (sub === "/events") {
        res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache", connection: "keep-alive", ...cors });
        const send = (ev) => res.write(`id: ${ev.seq}\nevent: ${ev.type}\ndata: ${JSON.stringify(ev)}\n\n`);
        for (const ev of run.events) send(ev);
        if (run.events.some((e) => e.type === "done")) return res.end();
        const listener = (ev) => { send(ev); if (ev.type === "done") { run.listeners.delete(listener); res.end(); } };
        run.listeners.add(listener);
        const hb = setInterval(() => res.write(": heartbeat\n\n"), 15000);
        req.on("close", () => { clearInterval(hb); run.listeners.delete(listener); });
        return;
      }
      if (sub === "/answer" && method === "POST") {
        if (run.status !== "waiting_clarification") return err(res, 409, "Run is not waiting for an answer");
        run.waiters.answer?.(body.answer);
        return json(res, 200, { status: "running" });
      }
      if (sub === "/approve" && method === "POST") {
        if (run.status !== "waiting_approval") return err(res, 409, "Run is not waiting for approval");
        run.waiters.approve?.(!!body.approved);
        return json(res, 200, { status: body.approved ? "running" : "declined" });
      }
      if (sub === "/cancel" && method === "POST") {
        if (["completed", "failed", "declined", "cancelled"].includes(run.status)) return err(res, 409, "Run already finished");
        run.status = "cancelled";
        run.finished_at = now();
        run.waiters.answer?.(""); run.waiters.approve?.(false);
        return json(res, 200, { status: "cancelled" });
      }
    }

    if (path === "/ideas" && method === "GET") {
      const list = [...ideas.values()].filter((i) => i.user === user.id).map((i) => ({
        id: i.id, title: i.title, source: i.source, created_at: i.created_at, latest_version: i.versions.length, latest_verdict: latestVerdict(i),
      }));
      return json(res, 200, list.reverse());
    }
    if ((m = path.match(/^\/ideas\/([^/]+)\/versions$/))) {
      const idea = ideas.get(m[1]);
      if (!idea || idea.user !== user.id) return err(res, 404, "Idea not found");
      return json(res, 200, idea.versions);
    }
    if ((m = path.match(/^\/ideas\/([^/]+)\/(challenge|whatif)$/)) && method === "POST") {
      const idea = ideas.get(m[1]);
      if (!idea || idea.user !== user.id) return err(res, 404, "Idea not found");
      const last = idea.versions[idea.versions.length - 1];
      const text = last.text;
      const version = idea.versions.length + 1;
      if (m[2] === "challenge") {
        const removed = /unsupported|fake|made up/i.test(body.claim_text || "");
        const override = Object.fromEntries(last.verdict.scores.map((s) => [s.dimension, s.dimension === body.dimension && removed ? Math.max(0, s.score - 0.8) : s.score]));
        const verdict = makeVerdict({ ideaId: idea.id, version, runId: `run_${randomUUID().slice(0, 8)}`, text, weights: weights(), override });
        idea.versions.push({ version, text, created_at: now(), verdict, change: removed ? `Challenge removed claim on ${body.dimension}` : `Challenge defended claim on ${body.dimension}` });
        return json(res, 200, {
          outcome: removed ? "removed" : "defended", supported: !removed,
          reason: removed ? "No cited evidence contains this claim; it was removed and the dimension penalised." : "The cited evidence directly supports this claim.",
          verified_evidence_ids: removed ? [] : EVIDENCE.slice(0, 2).map((e) => e.evidence_id), verdict,
        });
      }
      const dim = body.dimension;
      const override = Object.fromEntries(last.verdict.scores.map((s) => [s.dimension, s.dimension === dim ? Math.min(5, s.score + Number(body.delta || 1)) : s.score]));
      const verdict = makeVerdict({ ideaId: idea.id, version, runId: `run_${randomUUID().slice(0, 8)}`, text, weights: weights(), override });
      idea.versions.push({ version, text: `${text}\n\nChange applied: ${body.change}`, created_at: now(), verdict, change: body.change });
      return json(res, 200, { verdict });
    }
    if (path === "/compare") {
      const a = ideas.get(url.searchParams.get("a")), b = ideas.get(url.searchParams.get("b"));
      if (!a || !b) return err(res, 404, "Idea not found");
      const va = latestVerdict(a), vb = latestVerdict(b);
      return json(res, 200, {
        idea_a: { id: a.id, title: a.title, version: a.versions.length, verdict: va },
        idea_b: { id: b.id, title: b.title, version: b.versions.length, verdict: vb },
        dimensions: DIMS.map((d) => {
          const x = va.scores.find((s) => s.dimension === d).score, y = vb.scores.find((s) => s.dimension === d).score;
          return { dimension: d, a: x, b: y, delta: round(y - x, 1) };
        }),
      });
    }

    if (path === "/system/kb") {
      return json(res, 200, {
        stats: { total_cards: 1284, total_chunks: 5120, by_source: { hackernews: 420, reddit: 388, github: 240, producthunt: 150, yc: 86 }, ingestion_runs: 12, freshness_ratio: 0.82, niches_covered: 9, last_ingest_at: new Date(Date.now() - 3 * 3600e3).toISOString() },
        niches: [
          { name: "Education tools", size: 142, trend_slope: 0.34, trend_status: "rising", monthly_series: [12, 14, 15, 19, 24, 28].map((m, i) => ({ month: `2026-0${i + 1}`, mentions: m })), gaps: [] },
          { name: "Campus life", size: 77, trend_slope: 0.02, trend_status: "flat", monthly_series: [9, 10, 9, 11, 10, 10].map((m, i) => ({ month: `2026-0${i + 1}`, mentions: m })), gaps: [] },
          { name: "Habit apps", size: 311, trend_slope: -0.12, trend_status: "saturated", monthly_series: [40, 44, 41, 39, 36, 33].map((m, i) => ({ month: `2026-0${i + 1}`, mentions: m })), gaps: [] },
        ],
      });
    }
    if (path === "/system/agentops") {
      return json(res, 200, {
        total_runs: runs.size + 18, total_steps: 412 + runs.size * 20, cost_per_verdict_usd: 0.0214, avg_latency_ms: 842, cache_hit_rate: 0.31, errors: 2, fallbacks: 3, approvals: 4, blocked_injections: 1,
        agent_avg_latency_ms: { intake: 120, retriever: 210, estimator: 1180, critic: 1320, ideator: 2400, skeptic: 960 },
        latest_drift: { status: "ok", metric: "score_distribution_psi", value: 0.07, threshold: 0.2, checked_at: now() },
      });
    }
    if (path === "/system/scout" && method === "POST") {
      await sleep(900);
      return json(res, 200, { fetched: 24, ingested: 19, errors: (body.sources || []).includes("reddit") ? { reddit: "429 rate limited" } : {} });
    }
    if ((m = path.match(/^\/system\/runs\/([^/]+)\/trace$/))) {
      const run = runs.get(m[1]);
      if (!run) return json(res, 200, [{ run_id: m[1], step_id: 0, parent_step: null, agent: "verdict_engine", kind: "decision", tool: null, input: "re-score", output: "Recomputed verdict deterministically", tokens_in: 0, tokens_out: 0, cost_usd: 0, latency_ms: 4, retries: 0, model: null, cache_hit: false, error: null, ts: now() }]);
      return json(res, 200, run.events.filter((e) => ["tool_call", "llm_call", "decision"].includes(e.type)).map((e, i) => ({
        run_id: run.run_id, step_id: i, parent_step: i ? i - 1 : null, agent: e.agent || "system", kind: e.type, tool: e.tool || null,
        input: e.payload || e.message, output: e.message, tokens_in: e.tokens_in || 0, tokens_out: e.tokens_out || 0, cost_usd: e.cost_usd || 0,
        latency_ms: e.latency_ms || 0, retries: 0, model: e.model || null, cache_hit: !!e.cache_hit, error: null, ts: e.ts,
      })));
    }
    if (path === "/system/prompts") {
      return json(res, 200, {
        prompts: [["ideator", "v4", "a1b2c3d"], ["skeptic", "v3", "e4f5a6b"], ["critic", "v5", "c7d8e9f"]].map(([name, version, sha]) => ({ name, version, sha })),
        rubrics: DIMS.map((d) => ({ name: d, version: "v3", sha: hash(d).toString(16).slice(0, 7) })),
      });
    }
    return err(res, 404, `No route ${method} ${path}`);
  } catch (e) {
    console.error(e);
    return err(res, 500, String(e));
  }
});

server.listen(PORT, () => console.log(`Ideon mock API on http://localhost:${PORT}`));
