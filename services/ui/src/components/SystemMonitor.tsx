import React, { useState } from "react";
import { Activity, Database, RefreshCw, Rocket, Server } from "lucide-react";
import { FaHackerNews } from "react-icons/fa";
import { SiGithub, SiProducthunt, SiReddit, SiYcombinator } from "react-icons/si";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { AgentOpsDashboard, KbSystemResponse, SystemStatusResponse } from "../api";
import { api } from "../api";
import { Badge, Button, Card } from "./ui/primitives";

interface Props {
  systemStatus: SystemStatusResponse | null;
  kbData: KbSystemResponse | null;
  agentOps: AgentOpsDashboard | null;
  onRefresh: () => Promise<void>;
}

const SOURCE_ICONS: Record<string, React.ReactNode> = {
  hackernews: <FaHackerNews className="h-4 w-4 text-orange-400" />,
  github: <SiGithub className="h-4 w-4 text-slate-200" />,
  yc: <SiYcombinator className="h-4 w-4 text-orange-500" />,
  producthunt: <SiProducthunt className="h-4 w-4 text-rose-400" />,
  reddit: <SiReddit className="h-4 w-4 text-orange-500" />,
};

export const SystemMonitor: React.FC<Props> = ({ systemStatus, kbData, agentOps, onRefresh }) => {
  const [scouting, setScouting] = useState(false);
  const [scoutMsg, setScoutMsg] = useState("");

  async function handleRunScout() {
    setScouting(true);
    setScoutMsg("");
    try {
      const res = await api.triggerScout(["hackernews", "github", "yc", "producthunt", "reddit"], 5);
      setScoutMsg(`Scouted ${res.fetched} cards, ingested ${res.ingested} new cards.`);
      await onRefresh();
    } catch (err) {
      setScoutMsg(err instanceof Error ? err.message : "Scout failed");
    } finally {
      setScouting(false);
    }
  }

  const sourceChartData = Object.entries(kbData?.stats.by_source ?? {}).map(([source, count]) => ({
    source,
    count,
  }));

  const agentLatencyData = Object.entries(agentOps?.agent_avg_latency_ms ?? {}).map(([agent, ms]) => ({
    agent,
    ms,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">Live System & AgenticOps Telemetry</h2>
          <p className="text-sm text-slate-400">
            Real-time microservice health, Knowledge Base coverage, and agent cost/latency metrics.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => void onRefresh()}>
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          <Button size="sm" onClick={handleRunScout} disabled={scouting}>
            <Rocket className="h-3.5 w-3.5" />
            {scouting ? "Scouting..." : "Run Live Scout"}
          </Button>
        </div>
      </div>

      {scoutMsg && (
        <div className="rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-4 py-2.5 text-sm text-indigo-200">
          {scoutMsg}
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-4">
          <div className="text-xs text-slate-400">KB Cards / Chunks</div>
          <div className="mt-1 font-mono text-2xl font-bold text-white">
            {kbData?.stats.total_cards ?? 0}{" "}
            <span className="text-sm font-normal text-slate-400">/ {kbData?.stats.total_chunks ?? 0}</span>
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-400">Agent Runs / Steps</div>
          <div className="mt-1 font-mono text-2xl font-bold text-white">
            {agentOps?.total_runs ?? 0}{" "}
            <span className="text-sm font-normal text-slate-400">/ {agentOps?.total_steps ?? 0}</span>
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-400">Cost / Verdict</div>
          <div className="mt-1 font-mono text-2xl font-bold text-emerald-400">
            ${(agentOps?.cost_per_verdict_usd ?? 0).toFixed(4)}
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-400">Cache Hits / Misses</div>
          <div className="mt-1 font-mono text-2xl font-bold text-indigo-400">
            {systemStatus?.cache_hits ?? 0}{" "}
            <span className="text-sm font-normal text-slate-400">/ {systemStatus?.cache_misses ?? 0}</span>
          </div>
        </Card>
      </div>

      {/* 9-Service Health Grid */}
      <Card>
        <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-white">
          <Server className="h-4 w-4 text-indigo-400" />
          Microservice Health Matrix
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {(systemStatus?.services ?? []).map((svc) => (
            <div
              key={svc.name}
              className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3.5 py-2.5"
            >
              <div className="flex items-center gap-2.5">
                <span
                  className={`h-2.5 w-2.5 rounded-full ${
                    svc.status === "ok"
                      ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]"
                      : "bg-rose-500"
                  }`}
                />
                <span className="font-mono text-sm text-slate-200">{svc.name}</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs text-slate-400">{svc.latency_ms}ms</span>
                <Badge variant={svc.status === "ok" ? "success" : "destructive"}>{svc.status}</Badge>
              </div>
            </div>
          ))}
        </div>
      </Card>

      {/* Charts: KB Sources & Agent Latency */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-white">
            <Database className="h-4 w-4 text-indigo-400" />
            Knowledge Base Sources
          </div>
          <div className="mb-3 flex flex-wrap gap-3">
            {Object.entries(kbData?.stats.by_source ?? {}).map(([src, cnt]) => (
              <div key={src} className="flex items-center gap-1.5 text-xs text-slate-300">
                {SOURCE_ICONS[src] ?? null}
                <span>{src}:</span>
                <span className="font-mono font-semibold text-white">{cnt}</span>
              </div>
            ))}
          </div>
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={sourceChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="source" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} />
                <Bar dataKey="count" fill="#6366f1" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card>
          <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-white">
            <Activity className="h-4 w-4 text-emerald-400" />
            Agent Latency Breakdown (ms)
          </div>
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={agentLatencyData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="agent" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} />
                <Bar dataKey="ms" fill="#10b981" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>
    </div>
  );
};
