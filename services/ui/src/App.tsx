import React, { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  Compass,
  Cpu,
  History,
  LogIn,
  Play,
  ShieldCheck,
  Sparkles,
  User,
  UserPlus,
} from "lucide-react";
import {
  api,
  type AgentOpsDashboard,
  type KbSystemResponse,
  type StudentProfile,
  type SystemStatusResponse,
  type VerdictResult,
  type WhatIfProposal,
} from "./api";
import { SystemMonitor } from "./components/SystemMonitor";
import { VerdictCard } from "./components/VerdictCard";
import { Badge, Button, Card, Input, Textarea } from "./components/ui/primitives";

type Tab = "validate" | "discover" | "profile" | "history" | "system";

export default function App() {
  const [token, setToken] = useState<string>("");
  const [email, setEmail] = useState("student@ideon.dev");
  const [password, setPassword] = useState("password123");
  const [tab, setTab] = useState<Tab>("validate");
  const [statusMsg, setStatusMsg] = useState("");
  const [loading, setLoading] = useState(false);

  const [systemStatus, setSystemStatus] = useState<SystemStatusResponse | null>(null);
  const [kbData, setKbData] = useState<KbSystemResponse | null>(null);
  const [agentOps, setAgentOps] = useState<AgentOpsDashboard | null>(null);

  const [profile, setProfile] = useState<StudentProfile>({
    skills: ["python", "react", "kubernetes"],
    hours_per_week: 12,
    weeks_available: 10,
    team_size: 2,
    compute: "laptop",
    goal: "portfolio",
    interests: ["devtools"],
  });

  const [nicheWish, setNicheWish] = useState("devtools");
  const [discoveredIdeas, setDiscoveredIdeas] = useState<
    Array<{
      idea_id: string;
      title: string;
      text: string;
      evidence_ids?: string[];
      verdict?: VerdictResult;
    }>
  >([]);
  const [compareIds, setCompareIds] = useState<string[]>([]);

  const [ideaTitle, setIdeaTitle] = useState("");
  const [ideaText, setIdeaText] = useState("");
  const [liveEvents, setLiveEvents] = useState<
    Array<{ step_id: number; agent: string; kind: string; tool?: string; cost_usd: number }>
  >([]);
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

  const refreshSystemTelemetry = useCallback(async () => {
    try {
      const [sys, kb, ops] = await Promise.all([
        api.getSystemStatus(),
        api.getKb(),
        api.getAgentOps(),
      ]);
      setSystemStatus(sys);
      setKbData(kb);
      setAgentOps(ops);
    } catch {
      // Gateway may not be running in isolated unit tests
    }
  }, []);

  useEffect(() => {
    void refreshSystemTelemetry();
    const timer = setInterval(() => void refreshSystemTelemetry(), 15000);
    return () => clearInterval(timer);
  }, [refreshSystemTelemetry]);

  const healthyCount = (systemStatus?.services ?? []).filter((s) => s.status === "ok").length;
  const totalCount = systemStatus?.services.length ?? 9;

  async function handleAuth(mode: "login" | "register") {
    setStatusMsg("");
    try {
      const res = mode === "login" ? await api.login(email, password) : await api.register(email, password);
      setToken(res.access_token);
      setStatusMsg(`Signed in as ${email}`);
      try {
        const p = await api.getProfile(res.access_token);
        setProfile(p);
      } catch {
        // default profile
      }
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Authentication failed");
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
    setLoading(true);
    setStatusMsg("");
    try {
      const res = await api.discover(token, nicheWish);
      setDiscoveredIdeas(res.result?.ideas ?? []);
      void refreshSystemTelemetry();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Discover failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleValidate(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setStatusMsg("");
    setLiveEvents([]);
    try {
      const res = await api.validate(token, ideaTitle, ideaText);
      if (res.pending_approval) {
        setPendingApproval({ run_id: res.run_id, ...res.pending_approval });
      }
      if (res.run_id && res.run_id !== "cached") {
        try {
          const runDetail = await api.getRun(token, res.run_id);
          setLiveEvents(runDetail.events ?? []);
        } catch {
          // ignore if cached
        }
      }
      if (res.result) {
        setVerdict(res.result);
      }
      void refreshSystemTelemetry();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Validation failed");
    } finally {
      setLoading(false);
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
    try {
      const list = await api.listIdeas(token);
      setHistory(list);
    } catch {
      // ignore
    }
  }

  const navItems: Array<{ id: Tab; label: string; icon: React.ReactNode }> = [
    { id: "validate", label: "Validate", icon: <ShieldCheck className="h-4 w-4" /> },
    { id: "discover", label: "Discover", icon: <Compass className="h-4 w-4" /> },
    { id: "profile", label: "Profile", icon: <User className="h-4 w-4" /> },
    { id: "history", label: "History", icon: <History className="h-4 w-4" /> },
    { id: "system", label: "System & Ops", icon: <Activity className="h-4 w-4" /> },
  ];

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-3.5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-md shadow-indigo-950">
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-lg font-bold tracking-tight text-white">Ideon</h1>
                <Badge variant="default" className="text-[10px]">
                  Go / No-Go
                </Badge>
              </div>
              <p className="text-xs text-slate-400">Multi-Agent Idea Validator</p>
            </div>
          </div>

          {/* Live System Health Pill */}
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setTab("system")}
              className="flex items-center gap-2 rounded-full border border-slate-800 bg-slate-900 px-3 py-1.5 text-xs text-slate-300 transition hover:border-slate-700 cursor-pointer"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  healthyCount === totalCount && healthyCount > 0
                    ? "bg-emerald-400 animate-pulse"
                    : healthyCount > 0
                      ? "bg-amber-400"
                      : "bg-slate-500"
                }`}
              />
              <span className="font-mono">
                {systemStatus ? `${healthyCount}/${totalCount} Services` : "Checking..."}
              </span>
              <span className="text-slate-500">|</span>
              <span className="font-mono text-indigo-300">
                {kbData?.stats.total_cards ?? 0} KB cards
              </span>
            </button>

            {!token ? (
              <div className="flex items-center gap-2">
                <Input
                  aria-label="Email"
                  className="w-40"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
                <Input
                  aria-label="Password"
                  type="password"
                  className="w-32"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <Button size="sm" onClick={() => void handleAuth("login")}>
                  <LogIn className="h-3.5 w-3.5" />
                  Log In
                </Button>
                <Button size="sm" variant="secondary" onClick={() => void handleAuth("register")}>
                  <UserPlus className="h-3.5 w-3.5" />
                  Sign Up
                </Button>
              </div>
            ) : (
              <Badge variant="success" className="px-3 py-1">
                {email}
              </Badge>
            )}
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-6xl px-6 py-8">
        {/* Tabs */}
        <nav className="mb-8 flex flex-wrap gap-2 border-b border-slate-800 pb-4">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                setTab(item.id);
                if (item.id === "history") void loadHistory();
                if (item.id === "system") void refreshSystemTelemetry();
              }}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-all cursor-pointer ${
                tab === item.id
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-slate-400 hover:bg-slate-900 hover:text-slate-100"
              }`}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </nav>

        {statusMsg && (
          <div className="mb-6 rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-4 py-3 text-sm text-indigo-200">
            {statusMsg}
          </div>
        )}

        <AnimatePresence>
          {tab === "validate" && (
            <motion.div
              key="validate"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="space-y-6"
            >
              <div className="grid gap-6 lg:grid-cols-12">
                <Card className="lg:col-span-7">
                  <h2 className="mb-1 text-lg font-semibold text-white">Validate an Idea</h2>
                  <p className="mb-5 text-sm text-slate-400">
                    Submit your project idea. Four parallel scorers evaluate KB evidence, and M11
                    computes a deterministic Go / No-Go verdict.
                  </p>
                  <form onSubmit={handleValidate} className="space-y-4">
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-slate-300">
                        Idea Title
                      </label>
                      <Input
                        placeholder="e.g., Kubernetes NetworkPolicy Visualizer"
                        value={ideaTitle}
                        onChange={(e) => setIdeaTitle(e.target.value)}
                        required
                      />
                    </div>
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-slate-300">
                        Problem & Solution Description
                      </label>
                      <Textarea
                        rows={4}
                        placeholder="Describe the problem, target user, and proposed architecture..."
                        value={ideaText}
                        onChange={(e) => setIdeaText(e.target.value)}
                        required
                      />
                    </div>
                    <Button type="submit" disabled={loading || !token}>
                      <Play className="h-4 w-4" />
                      {loading ? "Running Agents..." : token ? "Run Validation" : "Sign In to Validate"}
                    </Button>
                  </form>
                </Card>

                {/* Live Agent Pipeline Monitor */}
                <Card className="lg:col-span-5">
                  <div className="mb-3 flex items-center justify-between">
                    <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                      <Sparkles className="h-4 w-4 text-indigo-400" />
                      Live Agent Execution Trace
                    </h3>
                    <Badge variant="neutral" className="font-mono">
                      {liveEvents.length} steps
                    </Badge>
                  </div>

                  {liveEvents.length === 0 ? (
                    <div className="flex h-48 flex-col items-center justify-center rounded-lg border border-dashed border-slate-800 text-center text-xs text-slate-500">
                      <Activity className="mb-2 h-6 w-6 text-slate-600" />
                      Submit an idea to watch each agent step, tool call, and spend live.
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      {liveEvents.map((ev) => (
                        <div
                          key={ev.step_id}
                          className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
                        >
                          <div>
                            <span className="font-mono text-indigo-400">#{ev.step_id}</span>{" "}
                            <span className="font-semibold text-slate-200">{ev.agent}</span>
                            {ev.tool && (
                              <span className="ml-2 font-mono text-slate-400">[{ev.tool}]</span>
                            )}
                          </div>
                          <span className="font-mono text-emerald-400">${ev.cost_usd.toFixed(4)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              </div>

              {pendingApproval && (
                <Card className="border-amber-500/40 bg-amber-500/10">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <div className="text-sm text-amber-100">
                      <strong>Approval Required ({pendingApproval.action}):</strong>{" "}
                      {pendingApproval.reason} (Est. ${pendingApproval.estimated_cost_usd.toFixed(2)})
                    </div>
                    <div className="flex gap-2">
                      <Button size="sm" onClick={() => void handleApproval(true)}>
                        Approve
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => void handleApproval(false)}>
                        Decline
                      </Button>
                    </div>
                  </div>
                </Card>
              )}

              {verdict && (
                <VerdictCard
                  verdict={verdict}
                  onChallenge={handleChallenge}
                  onApplyWhatIf={handleApplyWhatIf}
                />
              )}
            </motion.div>
          )}

          {tab === "discover" && (
            <motion.div
              key="discover"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="space-y-6"
            >
              <Card>
                <h2 className="mb-1 text-lg font-semibold text-white">Discover Ideas</h2>
                <p className="mb-4 text-sm text-slate-400">
                  Ideator, Gap Analyst, and Skeptic debate over Knowledge Base trends to propose
                  profile-matched ideas.
                </p>
                <form onSubmit={handleDiscover} className="flex flex-wrap gap-3">
                  <Input
                    className="max-w-md"
                    placeholder="Niche or topic (e.g. devtools, edtech, kubernetes)"
                    value={nicheWish}
                    onChange={(e) => setNicheWish(e.target.value)}
                  />
                  <Button type="submit" disabled={loading || !token}>
                    <Compass className="h-4 w-4" />
                    {loading ? "Discovering..." : token ? "Discover" : "Sign In to Discover"}
                  </Button>
                </form>

                {discoveredIdeas.length > 0 && (
                  <div className="mt-6 grid gap-4 md:grid-cols-2">
                    {discoveredIdeas.map((idea) => (
                      <div
                        key={idea.idea_id}
                        className="rounded-xl border border-slate-800 bg-slate-950/60 p-4"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <h3 className="font-semibold text-white">{idea.title}</h3>
                          {idea.verdict && (
                            <Badge
                              variant={
                                idea.verdict.verdict === "GO"
                                  ? "success"
                                  : idea.verdict.verdict === "PIVOT"
                                    ? "warning"
                                    : idea.verdict.verdict === "NO-GO"
                                      ? "destructive"
                                      : "neutral"
                              }
                            >
                              {idea.verdict.verdict} ({idea.verdict.score.toFixed(0)})
                            </Badge>
                          )}
                        </div>
                        <p className="mt-1.5 text-sm text-slate-300">{idea.text}</p>
                        {idea.verdict?.reason && (
                          <p className="mt-1.5 text-xs text-slate-400">{idea.verdict.reason}</p>
                        )}
                        <div className="mt-3 flex items-center justify-between">
                          <span className="font-mono text-xs text-slate-500">
                            {idea.evidence_ids?.join(", ") || "On-demand scout"}
                          </span>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setIdeaTitle(idea.title);
                              setIdeaText(idea.text);
                              if (idea.verdict) setVerdict(idea.verdict);
                              setTab("validate");
                            }}
                          >
                            Open Verdict
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </motion.div>
          )}

          {tab === "profile" && (
            <motion.div
              key="profile"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
            >
              <Card className="max-w-xl">
                <h2 className="mb-4 text-lg font-semibold text-white">Student Profile</h2>
                <form onSubmit={handleSaveProfile} className="space-y-4">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-slate-300">Goal</label>
                    <select
                      className="h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100"
                      value={profile.goal}
                      onChange={(e) =>
                        setProfile({ ...profile, goal: e.target.value as StudentProfile["goal"] })
                      }
                    >
                      <option value="startup">Startup</option>
                      <option value="portfolio">Portfolio</option>
                      <option value="course_project">Course Project</option>
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-4">
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-slate-300">
                        Hours / week
                      </label>
                      <Input
                        type="number"
                        value={profile.hours_per_week}
                        onChange={(e) =>
                          setProfile({ ...profile, hours_per_week: Number(e.target.value) })
                        }
                      />
                    </div>
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-slate-300">
                        Weeks available
                      </label>
                      <Input
                        type="number"
                        value={profile.weeks_available}
                        onChange={(e) =>
                          setProfile({ ...profile, weeks_available: Number(e.target.value) })
                        }
                      />
                    </div>
                  </div>
                  <Button type="submit" disabled={!token}>
                    Save Profile
                  </Button>
                </form>
              </Card>
            </motion.div>
          )}

          {tab === "history" && (
            <motion.div
              key="history"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
            >
              <Card>
                <div className="mb-4">
                  <h2 className="text-lg font-semibold text-white">Idea History & Comparison</h2>
                  <p className="text-sm text-slate-400">
                    Every idea you validate is saved here with its version history. Select any two
                    ideas below to compare them across all 6 dimensions.
                  </p>
                </div>
                {history.length === 0 ? (
                  <p className="text-sm text-slate-400">
                    No saved ideas yet. Validate an idea first to track versions and compare.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {history.map((item) => {
                      const checked = compareIds.includes(item.id);
                      return (
                        <div
                          key={item.id}
                          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/60 px-4 py-3"
                        >
                          <label className="flex items-center gap-3 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                setCompareIds((prev) =>
                                  prev.includes(item.id)
                                    ? prev.filter((x) => x !== item.id)
                                    : [...prev.slice(-1), item.id]
                                )
                              }
                            />
                            <div>
                              <div className="font-medium text-white">{item.title}</div>
                              <div className="font-mono text-xs text-slate-400">
                                v{item.latest_version} · Score{" "}
                                {item.latest_verdict?.score.toFixed(1) ?? "-"}
                              </div>
                            </div>
                          </label>
                          <div className="flex items-center gap-2">
                            <Badge variant="neutral">
                              {item.latest_verdict?.verdict ?? "pending"}
                            </Badge>
                            {item.latest_verdict && (
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                  setVerdict(item.latest_verdict!);
                                  setTab("validate");
                                }}
                              >
                                View
                              </Button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {compareIds.length === 2 && (
                  <div className="mt-6 rounded-xl border border-indigo-500/30 bg-slate-950/80 p-4">
                    <h3 className="mb-3 text-sm font-semibold text-indigo-200">
                      Side-by-Side 6-Dimension Comparison
                    </h3>
                    {(() => {
                      const a = history.find((h) => h.id === compareIds[0])?.latest_verdict;
                      const b = history.find((h) => h.id === compareIds[1])?.latest_verdict;
                      if (!a || !b) return null;
                      return (
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="border-b border-slate-800 text-slate-400">
                              <th className="py-2">Dimension</th>
                              <th className="py-2">{history.find((h) => h.id === compareIds[0])?.title}</th>
                              <th className="py-2">{history.find((h) => h.id === compareIds[1])?.title}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {a.scores.map((sa) => {
                              const sb = b.scores.find((s) => s.dimension === sa.dimension);
                              return (
                                <tr key={sa.dimension} className="border-b border-slate-900">
                                  <td className="py-2 capitalize text-slate-300">
                                    {sa.dimension.replace("_", " ")}
                                  </td>
                                  <td className="py-2 font-mono text-indigo-300">{sa.score.toFixed(1)}</td>
                                  <td className="py-2 font-mono text-emerald-300">
                                    {sb ? sb.score.toFixed(1) : "-"}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      );
                    })()}
                  </div>
                )}
              </Card>
            </motion.div>
          )}

          {tab === "system" && (
            <motion.div
              key="system"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
            >
              <SystemMonitor
                systemStatus={systemStatus}
                kbData={kbData}
                agentOps={agentOps}
                onRefresh={refreshSystemTelemetry}
              />
            </motion.div>
          )}
        </AnimatePresence>
      </main>
    </div>
  );
}
