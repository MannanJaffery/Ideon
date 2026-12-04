import React from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  FileSearch,
  ShieldAlert,
  Sparkles,
  XCircle,
} from "lucide-react";
import {
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
} from "recharts";
import type { VerdictResult, WhatIfProposal } from "../api";
import { Badge, Button, Card } from "./ui/primitives";

interface Props {
  verdict: VerdictResult;
  onChallenge?: (dimension: string, claimText: string) => void;
  onApplyWhatIf?: (proposal: WhatIfProposal) => void;
}

const VERDICT_VARIANT: Record<VerdictResult["verdict"], "success" | "warning" | "destructive" | "neutral"> = {
  GO: "success",
  PIVOT: "warning",
  "NO-GO": "destructive",
  INSUFFICIENT_EVIDENCE: "neutral",
};

export const VerdictCard: React.FC<Props> = ({ verdict, onChallenge, onApplyWhatIf }) => {
  const radarData = verdict.scores.map((s) => ({
    dimension: s.dimension.replace("_", " "),
    score: s.score,
    fullMark: 5,
  }));

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25 }}
    >
      <Card className="space-y-6 border-slate-800 bg-slate-900/80" aria-label="Verdict Card">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
          <div className="flex flex-wrap items-center gap-2.5">
            <Badge variant={VERDICT_VARIANT[verdict.verdict]} className="px-3.5 py-1 text-sm font-bold">
              {verdict.verdict}
            </Badge>
            <Badge variant={verdict.stability === "STABLE" ? "default" : "warning"}>
              {verdict.stability}
            </Badge>
            <Badge variant="neutral" className="font-mono">
              v{verdict.version}
            </Badge>
          </div>

          <div className="flex items-center gap-6 text-right">
            <div>
              <div className="text-xs uppercase tracking-wider text-slate-400">Weighted Score</div>
              <div className="font-mono text-2xl font-bold text-white">
                {verdict.score.toFixed(1)}
                <span className="text-sm font-normal text-slate-400">/100</span>
              </div>
            </div>
            <div>
              <div className="text-xs uppercase tracking-wider text-slate-400">Confidence</div>
              <div className="font-mono text-2xl font-bold text-indigo-400">
                {(verdict.confidence * 100).toFixed(0)}%
              </div>
            </div>
          </div>
        </div>

        {/* Insufficient Evidence Alert */}
        {verdict.verdict === "INSUFFICIENT_EVIDENCE" && (
          <div
            role="alert"
            className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-200"
          >
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
            <div>
              <strong className="font-semibold">Insufficient Evidence:</strong>{" "}
              {verdict.reason ||
                "Missing required independent sources. The system abstains instead of guessing."}
            </div>
          </div>
        )}

        {/* Hard Gates */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          {(["evidence", "feasibility", "risk", "duplicate"] as const).map((g) => {
            const passed = verdict.gates[g] === "pass";
            return (
              <div
                key={g}
                className={`flex items-center justify-between rounded-lg border px-3 py-2 text-xs font-medium ${
                  passed
                    ? "border-emerald-500/25 bg-emerald-500/10 text-emerald-300"
                    : "border-rose-500/30 bg-rose-500/10 text-rose-300"
                }`}
              >
                <span className="capitalize">{g} Gate</span>
                {passed ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
              </div>
            );
          })}
        </div>

        {/* Radar Chart + Dimension Breakdown */}
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="flex flex-col items-center justify-center rounded-xl border border-slate-800/80 bg-slate-950/50 p-4 lg:col-span-5">
            <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              6-Dimension Profile
            </div>
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <RadarChart data={radarData}>
                  <PolarGrid stroke="#334155" />
                  <PolarAngleAxis dataKey="dimension" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                  <PolarRadiusAxis domain={[0, 5]} tick={false} axisLine={false} />
                  <Radar
                    name="Score"
                    dataKey="score"
                    stroke="#818cf8"
                    fill="#6366f1"
                    fillOpacity={0.35}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      borderRadius: "8px",
                      fontSize: "12px",
                    }}
                  />
                </RadarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="space-y-3 lg:col-span-7">
            {verdict.scores.map((s) => (
              <div
                key={s.dimension}
                className="rounded-lg border border-slate-800/80 bg-slate-950/50 p-3.5 transition-colors hover:border-slate-700"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold capitalize text-white">
                      {s.dimension.replace("_", " ")}
                    </span>
                    <span className="font-mono text-xs text-slate-400">
                      wt {verdict.weights[s.dimension] ?? 0}%
                    </span>
                  </div>
                  <div className="flex items-center gap-3 font-mono text-xs">
                    <span className="text-indigo-300">{s.score.toFixed(1)} / 5.0</span>
                    <span className="text-slate-400">conf {(s.confidence * 100).toFixed(0)}%</span>
                  </div>
                </div>

                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-indigo-500 transition-all"
                    style={{ width: `${(s.score / 5) * 100}%` }}
                  />
                </div>

                <p className="mt-2 text-xs leading-relaxed text-slate-300">{s.reason}</p>

                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 font-mono text-[11px] text-slate-400">
                    <FileSearch className="h-3.5 w-3.5 text-slate-500" />
                    <span>{s.evidence_ids.join(", ") || "No evidence IDs"}</span>
                  </div>
                  {onChallenge && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => onChallenge(s.dimension, s.reason)}
                    >
                      <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
                      Challenge
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* What would make this GO */}
        {verdict.what_would_make_go.length > 0 && (
          <div className="rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-4">
            <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-indigo-200">
              <Sparkles className="h-4 w-4 text-indigo-400" />
              What would make this GO?
            </div>
            <div className="space-y-2">
              {verdict.what_would_make_go.map((p, idx) => (
                <div
                  key={idx}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/70 px-3.5 py-2.5 text-sm"
                >
                  <span className="text-slate-200">
                    {p.change} <span className="font-mono text-emerald-400">→ {p.new_score.toFixed(1)}</span>{" "}
                    ({p.new_verdict})
                  </span>
                  {onApplyWhatIf && (
                    <Button size="sm" onClick={() => onApplyWhatIf(p)}>
                      Apply (Create v{verdict.version + 1})
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </Button>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Sensitivity Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3 font-mono text-xs text-slate-400">
          <span>
            Sensitivity: {verdict.sensitivity.runs} perturbations, {verdict.sensitivity.flipped} flipped
          </span>
          <span>Run ID: {verdict.run_id}</span>
        </div>
      </Card>
    </motion.div>
  );
};
