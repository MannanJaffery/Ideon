import * as React from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  CircleHelp,
  Gauge,
  Scale,
  Sparkles,
  TrendingUp,
  XCircle,
} from "lucide-react";
import type { ChallengeResult, DimensionScore, EvidenceItem, GateName, ValidateResult, Verdict, WhatIfProposal } from "../../api";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../../components/ui/card";
import { Tooltip } from "../../components/ui/misc";
import { fmtPct, titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";
import { ChallengeDialog, type ChallengeTarget } from "./ChallengeDialog";
import { CHART_COLORS, ScoreRadar } from "./charts";
import { EvidenceChip, EvidenceDrawer } from "./EvidenceDrawer";
import { VerdictBadge } from "./VerdictBadge";

export interface VerdictCardProps {
  verdict: Verdict;
  title?: string;
  /** Extra fields returned with a validation result. */
  result?: Pick<ValidateResult, "estimated_hours" | "risk_blocker" | "duplicate_product" | "idea_text">;
  evidence?: EvidenceItem[];
  onChallenge?: (dimension: string, claim: string) => Promise<ChallengeResult>;
  onApplyWhatIf?: (proposal: WhatIfProposal) => Promise<unknown> | void;
  applying?: string | null;
  className?: string;
}

const GATES: Array<{ key: GateName; label: string; help: string }> = [
  { key: "evidence", label: "Evidence", help: "Enough independent, real sources back the scores." },
  { key: "feasibility", label: "Feasibility", help: "Estimated effort fits the hours you can invest." },
  { key: "risk", label: "Risk", help: "No blocking legal, safety or data risk." },
  { key: "duplicate", label: "Duplicate", help: "Not a near-copy of an existing product." },
];

export function scoreTone(score: number) {
  if (score >= 3.5) return { bar: "bg-success", text: "text-success" };
  if (score >= 2.5) return { bar: "bg-warning", text: "text-warning" };
  return { bar: "bg-danger", text: "text-danger" };
}

function ScoreBar({ score }: { score: number }) {
  const tone = scoreTone(score);
  return (
    <div className="flex items-center gap-2">
      <div
        className="h-2 flex-1 overflow-hidden rounded-full bg-slate-200"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={5}
        aria-valuenow={score}
        aria-label="Score out of 5"
      >
        <div className={cn("h-full rounded-full", tone.bar)} style={{ width: `${Math.min(100, (score / 5) * 100)}%` }} />
      </div>
      <span className={cn("w-10 shrink-0 text-right font-mono text-sm font-semibold", tone.text)}>{score.toFixed(1)}</span>
    </div>
  );
}

function Stat({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <div title={hint}>
      <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="font-mono text-2xl font-semibold tabular-nums">{children}</p>
    </div>
  );
}

function InsufficientEvidencePanel({ verdict }: { verdict: Verdict }) {
  const missing: string[] = [];
  const reasons = verdict.gates.failure_reasons ?? {};
  if (reasons.evidence) missing.push(reasons.evidence);
  for (const s of verdict.scores) {
    if (s.abstained) missing.push(`${titleCase(s.dimension)} scorer abstained: ${s.reason}`);
    else if (!s.evidence_ids?.length) missing.push(`${titleCase(s.dimension)} has no supporting evidence attached.`);
  }
  return (
    <div
      role="alert"
      data-testid="insufficient-evidence"
      className="space-y-3 rounded-xl border border-warning-border bg-warning-soft p-5 text-amber-950"
    >
      <div className="flex items-start gap-3">
        <CircleHelp className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden />
        <div className="space-y-1">
          <h3 className="font-semibold">Not enough evidence to give a Go / No-Go</h3>
          <p className="text-sm">
            {verdict.reason ||
              "Ideon abstains instead of guessing. The knowledge base did not return enough independent, relevant sources for this idea."}
          </p>
        </div>
      </div>
      {missing.length > 0 && (
        <div>
          <p className="text-sm font-medium">What was missing</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
            {missing.map((m, i) => (
              <li key={i}>{m}</li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <p className="text-sm font-medium">What you can do</p>
        <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
          <li>Add specifics: the target user, the exact problem, and the niche or domain.</li>
          <li>
            Ask for fresh sources: run a scout from <strong>System &amp; Ops</strong>, then validate again.
          </li>
          <li>Rephrase around a narrower problem that real people already discuss online.</li>
        </ul>
      </div>
    </div>
  );
}

const THRESHOLD_LABELS: Record<string, string> = {
  t_go: "GO at or above",
  t_no: "NO-GO below",
  floor: "Dimension floor (any score under it blocks GO)",
};
const thresholdLabel = (k: string) => THRESHOLD_LABELS[k] ?? titleCase(k);

function ThresholdGauge({ score, thresholds }: { score: number; thresholds?: Record<string, number> }) {
  const ticks = Object.entries(thresholds ?? {}).filter(([k, v]) => k !== "floor" && typeof v === "number" && v > 0 && v <= 100);
  return (
    <div className="space-y-1">
      <div className="relative h-3 rounded-full bg-slate-200" role="img" aria-label={`Weighted score ${score.toFixed(1)} out of 100`}>
        <div className="absolute inset-y-0 left-0 rounded-full bg-primary/80" style={{ width: `${Math.min(100, Math.max(0, score))}%` }} />
        {ticks.map(([k, v]) => (
          <span
            key={k}
            title={`${thresholdLabel(k)}: ${v}`}
            className="absolute -top-1 h-5 w-0.5 bg-slate-700"
            style={{ left: `${v}%` }}
          />
        ))}
      </div>
      {ticks.length > 0 && (
        <p className="text-[11px] text-muted-foreground">
          Ticks: {ticks.map(([k, v]) => `${thresholdLabel(k)} ${v}`).join(" · ")}
        </p>
      )}
    </div>
  );
}

export function VerdictCard({
  verdict,
  title,
  result,
  evidence = [],
  onChallenge,
  onApplyWhatIf,
  applying,
  className,
}: VerdictCardProps) {
  const [drawerId, setDrawerId] = React.useState<string | null>(null);
  const [target, setTarget] = React.useState<ChallengeTarget | null>(null);
  const evidenceMap = React.useMemo(() => new Map(evidence.map((e) => [e.evidence_id, e])), [evidence]);
  const insufficient = verdict.verdict === "INSUFFICIENT_EVIDENCE";
  const failedGates = GATES.filter((g) => verdict.gates[g.key] === "fail");
  const radarSeries = [
    {
      name: `v${verdict.version}`,
      color: CHART_COLORS.primary,
      values: Object.fromEntries(verdict.scores.map((s) => [s.dimension, s.score])),
    },
  ];
  const sens = verdict.sensitivity;
  const weights = Object.entries(verdict.weights ?? {});
  const wsum = weights.reduce((a, [, v]) => a + v, 0) || 1;
  const pctW = (v: number) => (wsum > 1.5 ? (v / wsum) * 100 : v * 100);
  const gateExtra: Partial<Record<GateName, string | null | undefined>> = {
    risk: result?.risk_blocker,
    duplicate: result?.duplicate_product ? `Similar to: ${result.duplicate_product}` : undefined,
  };

  return (
    <Card className={cn("overflow-hidden", className)} aria-label="Verdict card" data-testid="verdict-card" data-verdict={verdict.verdict}>
      {/* Header */}
      <div className="space-y-4 border-b p-5 sm:p-6">
        {title && <h2 className="text-lg font-semibold leading-tight">{title}</h2>}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <VerdictBadge verdict={verdict.verdict} size="lg" testId="verdict-main" />
            <Tooltip
              content={
                verdict.stability === "STABLE"
                  ? "The verdict did not change under weight and score perturbations."
                  : "The verdict flipped in some perturbation runs. Treat it as borderline."
              }
            >
              <span>
                <Badge variant={verdict.stability === "STABLE" ? "success" : "warning"} data-testid="stability-badge">
                  {verdict.stability === "STABLE" ? <CheckCircle2 aria-hidden /> : <AlertTriangle aria-hidden />}
                  {verdict.stability === "STABLE" ? "Stable" : "Borderline"}
                </Badge>
              </span>
            </Tooltip>
            <Badge variant="neutral" className="font-mono" data-testid="version-badge">
              v{verdict.version}
            </Badge>
          </div>
          <div className="flex gap-8">
            <Stat label="Weighted score" hint="Weighted sum of the six dimensions, 0 to 100">
              {insufficient ? "n/a" : verdict.score.toFixed(1)}
              {!insufficient && <span className="text-sm font-normal text-muted-foreground">/100</span>}
            </Stat>
            <Stat label="Confidence" hint="Average scorer confidence">
              {fmtPct(verdict.confidence)}
            </Stat>
          </div>
        </div>
        {!insufficient && <ThresholdGauge score={verdict.score} thresholds={verdict.thresholds} />}
        {verdict.reason && !insufficient && <p className="text-sm text-slate-700">{verdict.reason}</p>}
        {result?.estimated_hours != null && (
          <p className="text-xs text-muted-foreground">
            Estimated effort <strong className="font-mono text-foreground">{result.estimated_hours}h</strong>
          </p>
        )}
      </div>

      <div className="space-y-8 p-5 sm:p-6">
        {insufficient && <InsufficientEvidencePanel verdict={verdict} />}

        {/* Gates */}
        <section aria-labelledby="gates-h" className="space-y-3">
          <h3 id="gates-h" className="text-sm font-semibold">
            Hard gates
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-4">
            {GATES.map((g) => {
              const pass = verdict.gates[g.key] === "pass";
              const why = verdict.gates.failure_reasons?.[g.key];
              const extra = gateExtra[g.key];
              return (
                <div
                  key={g.key}
                  data-testid={`gate-${g.key}`}
                  data-pass={pass}
                  className={cn(
                    "space-y-1.5 rounded-lg border p-3",
                    pass ? "border-success-border bg-success-soft" : "border-danger-border bg-danger-soft",
                  )}
                >
                  <div className={cn("flex items-center justify-between gap-2 text-sm font-semibold", pass ? "text-success" : "text-danger")}>
                    <span>{g.label}</span>
                    <span className="inline-flex items-center gap-1 text-xs">
                      {pass ? <CheckCircle2 className="size-4" aria-hidden /> : <XCircle className="size-4" aria-hidden />}
                      {pass ? "Pass" : "Fail"}
                    </span>
                  </div>
                  <p className="text-xs text-slate-700">{pass ? g.help : (why ?? g.help)}</p>
                  {!pass && why && <p className="text-[11px] text-slate-600">{g.help}</p>}
                  {extra && <p className="text-xs font-medium text-slate-800">{extra}</p>}
                </div>
              );
            })}
          </div>
          {failedGates.length > 0 && !insufficient && (
            <p className="text-xs text-muted-foreground">A failed hard gate caps the verdict regardless of the weighted score.</p>
          )}
        </section>

        {/* Scores */}
        <section aria-labelledby="scores-h" className="space-y-4">
          <div className="flex items-end justify-between gap-2">
            <h3 id="scores-h" className="text-sm font-semibold">
              Six dimension scores
            </h3>
            {verdict.weakest_dimension && (
              <Badge variant="warning">
                <TrendingUp aria-hidden /> Weakest: {titleCase(verdict.weakest_dimension)}
              </Badge>
            )}
          </div>
          <div className="grid gap-6 xl:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
            <div className="self-start rounded-xl border bg-muted/40 p-3">
              <ScoreRadar series={radarSeries} />
            </div>
            <ul className="space-y-4">
              {verdict.scores.map((s) => (
                <DimensionRow
                  key={s.dimension}
                  s={s}
                  weight={verdict.weights?.[s.dimension]}
                  weightPct={verdict.weights?.[s.dimension] != null ? pctW(verdict.weights[s.dimension]) : undefined}
                  weakest={verdict.weakest_dimension === s.dimension}
                  evidenceMap={evidenceMap}
                  onOpenEvidence={setDrawerId}
                  onChallenge={onChallenge ? () => setTarget({ dimension: s.dimension, claim: s.reason }) : undefined}
                />
              ))}
            </ul>
          </div>
        </section>

        {/* Weights, thresholds, sensitivity */}
        <section className="grid gap-6 xl:grid-cols-3" aria-label="How this verdict was computed">
          <Card className="shadow-none">
            <CardHeader className="pb-2">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Scale className="size-4 text-muted-foreground" aria-hidden /> Weights
              </CardTitle>
              <CardDescription className="text-xs">From your goal and profile.</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="space-y-1.5" data-testid="weights">
                {weights.map(([d, w]) => (
                  <li key={d} className="flex items-center justify-between gap-2 text-xs">
                    <span>{titleCase(d)}</span>
                    <span className="font-mono">{pctW(w).toFixed(0)}%</span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
          <Card className="shadow-none">
            <CardHeader className="pb-2">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Gauge className="size-4 text-muted-foreground" aria-hidden /> Thresholds
              </CardTitle>
              <CardDescription className="text-xs">Fixed cut-offs for each label.</CardDescription>
            </CardHeader>
            <CardContent>
              {verdict.thresholds && Object.keys(verdict.thresholds).length > 0 ? (
                <ul className="space-y-1.5" data-testid="thresholds">
                  {Object.entries(verdict.thresholds).map(([k, v]) => (
                    <li key={k} className="flex items-center justify-between gap-2 text-xs">
                      <span>{thresholdLabel(k)}</span>
                      <span className="font-mono">{v}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-muted-foreground">Not reported for this version.</p>
              )}
            </CardContent>
          </Card>
          <Card className="shadow-none" data-testid="sensitivity">
            <CardHeader className="pb-2">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Sparkles className="size-4 text-muted-foreground" aria-hidden /> Sensitivity
              </CardTitle>
              <CardDescription className="text-xs">Weights ±20% and least-confident score ±1.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              <p className="text-sm">
                <strong className="font-mono">
                  {sens.flipped}/{sens.runs}
                </strong>{" "}
                runs flipped the verdict
              </p>
              {sens.flip_details && sens.flip_details.length > 0 ? (
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-700">
                  {sens.flip_details.map((d, i) => (
                    <li key={i}>{d}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-muted-foreground">
                  {sens.flipped === 0 ? "No perturbation changed the label." : "Flip details not reported."}
                </p>
              )}
            </CardContent>
          </Card>
        </section>

        {/* What would make GO */}
        {verdict.what_would_make_go.length > 0 && (
          <section aria-labelledby="whatif-h" className="space-y-3">
            <div>
              <h3 id="whatif-h" className="text-sm font-semibold">
                What would make this a GO
              </h3>
              <p className="text-xs text-muted-foreground">
                Apply a change to re-score it as a new version. Your original stays in history.
              </p>
            </div>
            <ul className="space-y-2">
              {verdict.what_would_make_go.map((p, i) => {
                const key = `${p.dimension ?? "x"}-${p.change}`;
                return (
                  <li key={i} className="flex flex-col gap-3 rounded-lg border bg-card p-3 sm:flex-row sm:items-center" data-testid="whatif-item">
                    <div className="min-w-0 flex-1 space-y-1">
                      <p className="text-sm font-medium">{p.change}</p>
                      <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                        {p.dimension && <Badge variant="outline">{titleCase(p.dimension)}</Badge>}
                        <span className="font-mono">
                          {p.delta >= 0 ? "+" : ""}
                          {p.delta.toFixed(1)}
                        </span>
                        <ArrowRight className="size-3" aria-hidden />
                        <span className="font-mono">{p.new_score.toFixed(1)}</span>
                        <VerdictBadge verdict={p.new_verdict} />
                      </p>
                    </div>
                    {onApplyWhatIf && (
                      <Button
                        size="sm"
                        variant="outline"
                        loading={applying === key}
                        disabled={!!applying}
                        onClick={() => onApplyWhatIf(p)}
                        aria-label={`Apply: ${p.change}`}
                      >
                        Apply as new version
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        {verdict.versions && Object.keys(verdict.versions).length > 0 && (
          <p className="break-words font-mono text-[11px] text-muted-foreground">
            {Object.entries(verdict.versions)
              .map(([k, v]) => `${k}@${v}`)
              .join("  ·  ")}
          </p>
        )}
      </div>

      <EvidenceDrawer evidenceId={drawerId} item={drawerId ? evidenceMap.get(drawerId) : undefined} onClose={() => setDrawerId(null)} />
      {onChallenge && <ChallengeDialog target={target} onClose={() => setTarget(null)} onChallenge={onChallenge} />}
    </Card>
  );
}

function DimensionRow({
  s,
  weightPct,
  weakest,
  evidenceMap,
  onOpenEvidence,
  onChallenge,
}: {
  s: DimensionScore;
  weight?: number;
  weightPct?: number;
  weakest: boolean;
  evidenceMap: Map<string, EvidenceItem>;
  onOpenEvidence: (id: string) => void;
  onChallenge?: () => void;
}) {
  return (
    <li className="space-y-2" data-testid="dimension-row" data-dimension={s.dimension}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-sm font-semibold">{titleCase(s.dimension)}</span>
        {weightPct != null && <span className="text-xs text-muted-foreground">weight {weightPct.toFixed(0)}%</span>}
        {weakest && <Badge variant="warning">Weakest</Badge>}
        {s.abstained && <Badge variant="neutral">Abstained</Badge>}
        <span className="ml-auto text-xs text-muted-foreground">confidence {fmtPct(s.confidence)}</span>
      </div>
      <ScoreBar score={s.score} />
      <p className="text-sm text-slate-700">{s.reason}</p>
      <div className="flex flex-wrap items-center gap-1.5">
        {s.evidence_ids?.length ? (
          s.evidence_ids.map((id) => <EvidenceChip key={id} id={id} item={evidenceMap.get(id)} onOpen={onOpenEvidence} />)
        ) : (
          <span className="text-xs text-muted-foreground">No evidence attached</span>
        )}
        {onChallenge && (
          <Button size="sm" variant="ghost" className="ml-auto h-7 px-2 text-xs" onClick={onChallenge} aria-label={`Challenge ${titleCase(s.dimension)} claim`}>
            Challenge
          </Button>
        )}
      </div>
      {s.rubric_version && (
        <p className="font-mono text-[11px] text-muted-foreground">
          {s.rubric_version}
          {s.model ? ` · ${s.model}` : ""}
        </p>
      )}
    </li>
  );
}
