import React, { useState } from "react";
import { api, getApiBaseUrl, type StudentProfile, type VerdictResult, type WhatIfProposal } from "./api";
import { VerdictCard } from "./components/VerdictCard";

type Tab = "profile" | "discover" | "validate" | "history" | "agentops";

export default function App() {
  const [token, setToken] = useState<string>("");
  const [email, setEmail] = useState("student@ideon.dev");
  const [password, setPassword] = useState("password123");
  const [tab, setTab] = useState<Tab>("validate");
  const [statusMsg, setStatusMsg] = useState("");

  const [profile, setProfile] = useState<StudentProfile>({
    skills: ["python", "react"],
    hours_per_week: 12,
    weeks_available: 10,
    team_size: 2,
    compute: "laptop",
    goal: "portfolio",
    interests: ["devtools"],
  });

  const [nicheWish, setNicheWish] = useState("devtools");
  const [discoveredIdeas, setDiscoveredIdeas] = useState<Array<{ idea_id: string; title: string; text: string }>>([]);

  const [ideaTitle, setIdeaTitle] = useState("");
  const [ideaText, setIdeaText] = useState("");
  const [liveEvents, setLiveEvents] = useState<string[]>([]);
  const [pendingApproval, setPendingApproval] = useState<{
    run_id: string;
    action: string;
    estimated_cost_usd: number;
    reason: string;
  } | null>(null);
  const [verdict, setVerdict] = useState<VerdictResult | null>(null);
  const [history, setHistory] = useState<
    Array<{ id: string; title: string; latest_version: number; latest_verdict?: VerdictResult }>
  >([]);

  async function handleAuth(mode: "login" | "register") {
    try {
      const res = mode === "login" ? await api.login(email, password) : await api.register(email, password);
      setToken(res.access_token);
      setStatusMsg(`Signed in as ${email}`);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Auth failed");
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    try {
      const updated = await api.updateProfile(token, profile);
      setProfile(updated);
      setStatusMsg(`Profile saved (v${updated.profile_version ?? 1})`);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save profile");
    }
  }

  async function handleDiscover(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await api.discover(token, nicheWish);
      setDiscoveredIdeas(res.result?.ideas ?? []);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Discover failed");
    }
  }

  async function handleValidate(e: React.FormEvent) {
    e.preventDefault();
    setLiveEvents([`Connecting to ${getApiBaseUrl()}...`]);
    try {
      const res = await api.validate(token, ideaTitle, ideaText);
      if (res.pending_approval) {
        setPendingApproval({ run_id: res.run_id, ...res.pending_approval });
      }
      if (res.result) {
        setVerdict(res.result);
        setLiveEvents((prev) => [...prev, `Completed (${res.cache_hit ? "cache hit" : "fresh run"})`]);
      }
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Validation failed");
    }
  }

  async function handleApproval(approved: boolean) {
    if (!pendingApproval) return;
    const res = await api.approveRun(token, pendingApproval.run_id, approved);
    setPendingApproval(null);
    if (res.result) setVerdict(res.result);
  }

  async function handleChallenge(dimension: string, claimText: string) {
    if (!verdict) return;
    const res = await api.challenge(token, verdict.idea_id, claimText, dimension);
    setVerdict(res.verdict);
  }

  async function handleApplyWhatIf(proposal: WhatIfProposal) {
    if (!verdict) return;
    const res = await api.whatIf(token, verdict.idea_id, proposal);
    setVerdict(res.verdict);
  }

  async function loadHistory() {
    if (!token) return;
    const list = await api.listIdeas(token);
    setHistory(list);
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div>
          <h1>Ideon</h1>
          <small>Idea Generator with Go / No-Go</small>
        </div>
        {!token ? (
          <div style={{ display: "flex", gap: "0.5rem" }}>
            <input aria-label="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
            <input aria-label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
            <button type="button" className="btn-primary" onClick={() => handleAuth("login")}>
              Log In
            </button>
            <button type="button" className="btn-secondary" onClick={() => handleAuth("register")}>
              Sign Up
            </button>
          </div>
        ) : (
          <span>Signed in ({email})</span>
        )}
      </header>

      {statusMsg && <div className="alert-box">{statusMsg}</div>}

      <nav className="tabs">
        {(["profile", "discover", "validate", "history", "agentops"] as Tab[]).map((t) => (
          <button
            key={t}
            type="button"
            className={`tab-btn ${tab === t ? "active" : ""}`}
            onClick={() => {
              setTab(t);
              if (t === "history") void loadHistory();
            }}
          >
            {t.toUpperCase()}
          </button>
        ))}
      </nav>

      {tab === "profile" && (
        <form className="card form-grid" onSubmit={handleSaveProfile}>
          <h2>Student Profile</h2>
          <label>
            Goal
            <select
              value={profile.goal}
              onChange={(e) => setProfile({ ...profile, goal: e.target.value as StudentProfile["goal"] })}
            >
              <option value="startup">Startup</option>
              <option value="portfolio">Portfolio</option>
              <option value="course_project">Course Project</option>
            </select>
          </label>
          <label>
            Hours / week
            <input
              type="number"
              value={profile.hours_per_week}
              onChange={(e) => setProfile({ ...profile, hours_per_week: Number(e.target.value) })}
            />
          </label>
          <label>
            Weeks available
            <input
              type="number"
              value={profile.weeks_available}
              onChange={(e) => setProfile({ ...profile, weeks_available: Number(e.target.value) })}
            />
          </label>
          <button type="submit" className="btn-primary">
            Save Profile
          </button>
        </form>
      )}

      {tab === "discover" && (
        <section className="card">
          <h2>Discover Ideas</h2>
          <form onSubmit={handleDiscover} style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
            <input
              placeholder="Niche or topic (e.g. devtools, edtech)"
              value={nicheWish}
              onChange={(e) => setNicheWish(e.target.value)}
            />
            <button type="submit" className="btn-primary">
              Discover
            </button>
          </form>
          {discoveredIdeas.map((idea) => (
            <div key={idea.idea_id} className="dimension-row">
              <strong>{idea.title}</strong>
              <p>{idea.text}</p>
            </div>
          ))}
        </section>
      )}

      {tab === "validate" && (
        <>
          <form className="card form-grid" onSubmit={handleValidate}>
            <h2>Validate an Idea</h2>
            <input
              placeholder="Idea title"
              value={ideaTitle}
              onChange={(e) => setIdeaTitle(e.target.value)}
              required
            />
            <textarea
              rows={3}
              placeholder="Describe the problem, target user, and proposed solution..."
              value={ideaText}
              onChange={(e) => setIdeaText(e.target.value)}
              required
            />
            <button type="submit" className="btn-primary">
              Run Validation
            </button>
          </form>

          {liveEvents.length > 0 && (
            <div className="card">
              <h4>Live Agent Progress</h4>
              <ul>
                {liveEvents.map((ev, idx) => (
                  <li key={idx}>{ev}</li>
                ))}
              </ul>
            </div>
          )}

          {pendingApproval && (
            <div className="alert-box">
              <strong>Approval Required ({pendingApproval.action}):</strong> {pendingApproval.reason} (Est. $
              {pendingApproval.estimated_cost_usd.toFixed(2)})
              <div style={{ marginTop: "0.5rem", display: "flex", gap: "0.5rem" }}>
                <button type="button" className="btn-primary" onClick={() => handleApproval(true)}>
                  Approve
                </button>
                <button type="button" className="btn-secondary" onClick={() => handleApproval(false)}>
                  Decline
                </button>
              </div>
            </div>
          )}

          {verdict && (
            <VerdictCard
              verdict={verdict}
              onChallenge={handleChallenge}
              onApplyWhatIf={handleApplyWhatIf}
            />
          )}
        </>
      )}

      {tab === "history" && (
        <section className="card">
          <h2>Idea History & Comparison</h2>
          {history.length === 0 ? (
            <p>No saved ideas yet.</p>
          ) : (
            history.map((item) => (
              <div key={item.id} className="dimension-row">
                <strong>{item.title}</strong> — v{item.latest_version} ({item.latest_verdict?.verdict ?? "pending"})
              </div>
            ))
          )}
        </section>
      )}

      {tab === "agentops" && (
        <section className="card">
          <h2>AgenticOps Dashboard</h2>
          <p>Live traces, cost per verdict, cache hit rate, fallbacks, and drift metrics are exposed at /metrics.</p>
        </section>
      )}
    </div>
  );
}
