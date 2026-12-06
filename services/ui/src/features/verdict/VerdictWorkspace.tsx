import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { GitCompare } from "lucide-react";
import { toast } from "sonner";
import { api, errorMessage, type EvidenceItem, type IdeaVersion, type ValidateResult, type Verdict, type WhatIfProposal } from "../../api";
import { ErrorState } from "../../components/states";
import { Skeleton } from "../../components/ui/misc";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";
import { VerdictBadge } from "./VerdictBadge";
import { VerdictCard } from "./VerdictCard";

export const versionsKey = (ideaId: string) => ["idea", ideaId, "versions"] as const;

export function VersionDiff({ a, b, change }: { a: Verdict; b: Verdict; change?: string | null }) {
  const dims = Array.from(new Set([...a.scores.map((s) => s.dimension), ...b.scores.map((s) => s.dimension)]));
  const sa = new Map(a.scores.map((s) => [s.dimension, s.score]));
  const sb = new Map(b.scores.map((s) => [s.dimension, s.score]));
  const total = b.score - a.score;
  return (
    <Card className="space-y-3 p-4 shadow-none" data-testid="version-diff">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-semibold">
          v{a.version} vs v{b.version}
        </span>
        <VerdictBadge verdict={a.verdict} />
        <span aria-hidden>→</span>
        <VerdictBadge verdict={b.verdict} />
        <span className={cn("ml-auto font-mono text-sm font-semibold", total > 0 ? "text-success" : total < 0 ? "text-danger" : "text-muted-foreground")}>
          {total > 0 ? "+" : ""}
          {total.toFixed(1)} score
        </span>
      </div>
      {change && <p className="text-sm text-slate-700">Change: {change}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-muted-foreground">
              <th className="py-1 pr-4 font-medium">Dimension</th>
              <th className="px-2 py-1 text-right font-medium">v{a.version}</th>
              <th className="px-2 py-1 text-right font-medium">v{b.version}</th>
              <th className="py-1 pl-2 text-right font-medium">Delta</th>
            </tr>
          </thead>
          <tbody>
            {dims.map((d) => {
              const x = sa.get(d);
              const y = sb.get(d);
              const delta = x != null && y != null ? y - x : null;
              return (
                <tr key={d} className="border-t">
                  <td className="py-1.5 pr-4">{titleCase(d)}</td>
                  <td className="px-2 text-right font-mono">{x?.toFixed(1) ?? "-"}</td>
                  <td className="px-2 text-right font-mono">{y?.toFixed(1) ?? "-"}</td>
                  <td
                    className={cn(
                      "pl-2 text-right font-mono font-semibold",
                      delta == null || delta === 0 ? "text-muted-foreground" : delta > 0 ? "text-success" : "text-danger",
                    )}
                  >
                    {delta == null ? "-" : `${delta > 0 ? "+" : ""}${delta.toFixed(1)}`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

interface WorkspaceProps {
  /** A fresh validation result (includes evidence). */
  initial?: ValidateResult;
  /** Load versions of an existing idea (History). */
  ideaId?: string;
  title?: string;
  evidence?: EvidenceItem[];
}

/**
 * Verdict card plus everything that creates new versions: challenge a claim, apply a what-if, and switch/diff
 * between versions. Versions come from GET /ideas/{id}/versions and from mutation responses.
 */
export function VerdictWorkspace({ initial, ideaId: ideaIdProp, title, evidence }: WorkspaceProps) {
  const qc = useQueryClient();
  const ideaId = initial?.idea_id ?? ideaIdProp;
  const [local, setLocal] = React.useState<Map<number, Verdict>>(() => new Map());
  const [selected, setSelected] = React.useState<number | null>(initial?.version ?? null);
  const [showDiff, setShowDiff] = React.useState(false);
  const [applying, setApplying] = React.useState<string | null>(null);

  const versionsQuery = useQuery({
    queryKey: versionsKey(ideaId ?? ""),
    queryFn: () => api.ideaVersions(ideaId as string),
    enabled: !!ideaId,
  });

  // Reset when the idea changes.
  React.useEffect(() => {
    setLocal(new Map());
    setSelected(initial?.version ?? null);
    setShowDiff(false);
  }, [ideaId]); // eslint-disable-line react-hooks/exhaustive-deps

  const serverVersions: IdeaVersion[] = versionsQuery.data ?? [];
  const verdicts = React.useMemo(() => {
    const m = new Map<number, Verdict>();
    if (initial) m.set(initial.version, initial);
    for (const v of serverVersions) if (v.verdict) m.set(v.version, v.verdict);
    for (const [k, v] of local) m.set(k, v);
    return m;
  }, [initial, serverVersions, local]);

  const numbers = [...verdicts.keys()].sort((a, b) => a - b);
  const latest = numbers[numbers.length - 1];
  const current = verdicts.get(selected ?? latest) ?? (latest != null ? verdicts.get(latest) : undefined);
  const prev = current ? verdicts.get(numbers[numbers.indexOf(current.version) - 1]) : undefined;
  const changeText = serverVersions.find((v) => v.version === current?.version)?.change;

  const addVerdict = (v: Verdict) => {
    setLocal((m) => new Map(m).set(v.version, v));
    setSelected(v.version);
    if (ideaId) qc.invalidateQueries({ queryKey: versionsKey(ideaId) });
    qc.invalidateQueries({ queryKey: ["ideas"] });
  };

  const onChallenge = async (dimension: string, claim: string) => {
    const r = await api.challenge(ideaId as string, claim, dimension);
    addVerdict(r.verdict);
    toast[r.outcome === "removed" ? "warning" : "success"](r.outcome === "removed" ? "Claim removed" : "Claim defended", {
      description: `${r.reason} (now v${r.verdict.version})`,
    });
    return r;
  };

  const onApplyWhatIf = async (p: WhatIfProposal) => {
    setApplying(`${p.dimension ?? "x"}-${p.change}`);
    try {
      const r = await api.whatIf(ideaId as string, { change: p.change, dimension: p.dimension, delta: p.delta });
      addVerdict(r.verdict);
      const outcome = `${r.verdict.verdict}, score ${r.verdict.score.toFixed(1)}`;
      if (r.note) {
        // The engine re-scored honestly and the dimension did not move: say why instead of implying success.
        toast.warning(`Created v${r.verdict.version}, but the score did not move`, { description: `${r.note} (${outcome})`, duration: 12000 });
      } else {
        const moved = r.achieved_delta != null ? ` (${r.achieved_delta > 0 ? "+" : ""}${r.achieved_delta.toFixed(1)} on this dimension)` : "";
        toast.success(`Applied. Created v${r.verdict.version}${moved}`, { description: outcome });
      }
    } catch (e) {
      toast.error("Could not apply that change", { description: errorMessage(e) });
    } finally {
      setApplying(null);
    }
  };

  if (!current) {
    if (versionsQuery.isLoading) return <Skeleton className="h-96 w-full rounded-xl" />;
    if (versionsQuery.isError) return <ErrorState error={versionsQuery.error} onRetry={() => versionsQuery.refetch()} title="Could not load versions" />;
    return null;
  }

  const isInitial = initial && current.version === initial.version;
  const evidenceList = evidence ?? initial?.evidence ?? [];

  return (
    <div className="space-y-4" data-testid="verdict-workspace">
      {numbers.length > 1 && (
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Verdict versions">
          <span className="text-sm font-medium">Versions</span>
          {numbers.map((n) => {
            const v = verdicts.get(n)!;
            const active = n === current.version;
            return (
              <button
                key={n}
                type="button"
                aria-pressed={active}
                onClick={() => setSelected(n)}
                className={cn(
                  "inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-ring",
                  active ? "border-primary bg-primary-soft text-primary-soft-foreground" : "bg-card hover:bg-muted",
                )}
              >
                v{n}
                <VerdictBadge verdict={v.verdict} />
                <span className="font-mono text-xs">{v.score.toFixed(1)}</span>
              </button>
            );
          })}
          {prev && (
            <Button
              variant={showDiff ? "default" : "outline"}
              size="sm"
              className="ml-auto"
              onClick={() => setShowDiff((s) => !s)}
              aria-pressed={showDiff}
            >
              <GitCompare /> Compare v{prev.version} vs v{current.version}
            </Button>
          )}
        </div>
      )}
      {showDiff && prev && <VersionDiff a={prev} b={current} change={changeText} />}
      <VerdictCard
        verdict={current}
        title={title ?? initial?.title}
        result={isInitial ? initial : undefined}
        evidence={evidenceList}
        onChallenge={ideaId ? onChallenge : undefined}
        onApplyWhatIf={ideaId ? onApplyWhatIf : undefined}
        applying={applying}
      />
    </div>
  );
}
