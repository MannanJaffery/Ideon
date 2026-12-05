import * as React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, FlaskConical, GitCompareArrows, Minus } from "lucide-react";
import { api, type CompareResult } from "../../api";
import { EmptyState, ErrorState, PageHeader } from "../../components/states";
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";
import { Field, Select } from "../../components/ui/form";
import { Skeleton } from "../../components/ui/misc";
import { titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";
import { CHART_COLORS, ScoreRadar } from "../verdict/charts";
import { VerdictBadge } from "../verdict/VerdictBadge";
import { useIdeas } from "./HistoryPage";

function SideHeader({ side, color, label }: { side: CompareResult["idea_a"]; color: string; label: string }) {
  return (
    <Card className="p-4" style={{ borderTop: `3px solid ${color}` }}>
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      <h3 className="mt-0.5 line-clamp-2 text-base font-semibold leading-snug">{side.title}</h3>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <VerdictBadge verdict={side.verdict.verdict} />
        <span className="font-mono text-sm font-semibold">{side.verdict.score.toFixed(1)}</span>
        <span className="font-mono text-xs text-muted-foreground">v{side.version}</span>
      </div>
    </Card>
  );
}

export function CompareView({ data }: { data: CompareResult }) {
  const A = data.idea_a;
  const B = data.idea_b;
  const aWins = data.dimensions.filter((d) => d.delta < 0).length;
  const bWins = data.dimensions.filter((d) => d.delta > 0).length;
  const totalDelta = B.verdict.score - A.verdict.score;
  const series = [
    { name: A.title, color: CHART_COLORS.primary, values: Object.fromEntries(data.dimensions.map((d) => [d.dimension, d.a])) },
    { name: B.title, color: CHART_COLORS.secondary, values: Object.fromEntries(data.dimensions.map((d) => [d.dimension, d.b])) },
  ];
  return (
    <div className="space-y-6" data-testid="compare-view">
      <div className="grid gap-4 md:grid-cols-2">
        <SideHeader side={A} color={CHART_COLORS.primary} label="Idea A" />
        <SideHeader side={B} color={CHART_COLORS.secondary} label="Idea B" />
      </div>

      <Card className="p-4 text-sm" data-testid="compare-summary">
        <p>
          <strong>{totalDelta === 0 ? "Tied overall." : totalDelta > 0 ? `${B.title} leads overall` : `${A.title} leads overall`}</strong>{" "}
          <span className="text-muted-foreground">
            Weighted score difference{" "}
            <span className={cn("font-mono font-semibold", totalDelta > 0 ? "text-teal-700" : totalDelta < 0 ? "text-indigo-700" : "")}>
              {totalDelta > 0 ? "+" : ""}
              {totalDelta.toFixed(1)}
            </span>{" "}
            (B minus A). A is ahead on {aWins} dimension{aWins === 1 ? "" : "s"}, B on {bWins}.
          </span>
        </p>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Score profile overlay</CardTitle>
          </CardHeader>
          <CardContent>
            <ScoreRadar series={series} height={320} dimensions={data.dimensions.map((d) => d.dimension)} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Dimension comparison</CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="compare-table">
              <thead>
                <tr className="text-left text-xs text-muted-foreground">
                  <th className="py-1.5 pr-3 font-medium">Dimension</th>
                  <th className="px-2 py-1.5 text-right font-medium">A</th>
                  <th className="px-2 py-1.5 text-right font-medium">B</th>
                  <th className="py-1.5 pl-2 text-right font-medium">Delta (B-A)</th>
                </tr>
              </thead>
              <tbody>
                {data.dimensions.map((d) => (
                  <tr key={d.dimension} className="border-t" data-testid="compare-row">
                    <td className="py-2 pr-3">{titleCase(d.dimension)}</td>
                    <td className={cn("px-2 text-right font-mono", d.a > d.b && "font-semibold")}>{d.a.toFixed(1)}</td>
                    <td className={cn("px-2 text-right font-mono", d.b > d.a && "font-semibold")}>{d.b.toFixed(1)}</td>
                    <td className="py-2 pl-2 text-right">
                      <span
                        className={cn(
                          "inline-flex items-center gap-1 font-mono font-semibold",
                          d.delta > 0 ? "text-success" : d.delta < 0 ? "text-danger" : "text-muted-foreground",
                        )}
                      >
                        {d.delta > 0 ? <ArrowUp className="size-3" aria-hidden /> : d.delta < 0 ? <ArrowDown className="size-3" aria-hidden /> : <Minus className="size-3" aria-hidden />}
                        {d.delta > 0 ? "+" : ""}
                        {d.delta.toFixed(1)}
                      </span>
                    </td>
                  </tr>
                ))}
                <tr className="border-t-2 font-semibold">
                  <td className="py-2 pr-3">Weighted score</td>
                  <td className="px-2 text-right font-mono">{A.verdict.score.toFixed(1)}</td>
                  <td className="px-2 text-right font-mono">{B.verdict.score.toFixed(1)}</td>
                  <td className="py-2 pl-2 text-right font-mono">
                    {totalDelta > 0 ? "+" : ""}
                    {totalDelta.toFixed(1)}
                  </td>
                </tr>
              </tbody>
            </table>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export default function ComparePage() {
  const [params, setParams] = useSearchParams();
  const a = params.get("a") ?? "";
  const b = params.get("b") ?? "";
  const ideas = useIdeas();
  const same = !!a && a === b;
  const ready = !!a && !!b && !same;

  const compare = useQuery({
    queryKey: ["compare", a, b],
    queryFn: () => api.compare(a, b),
    enabled: ready,
  });

  const set = (key: "a" | "b", value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const list = ideas.data ?? [];
  return (
    <div>
      <PageHeader title="Compare ideas" description="Pick two ideas to overlay their six-dimension profiles and see where each one wins." />

      {ideas.isError && <ErrorState error={ideas.error} onRetry={() => ideas.refetch()} />}
      {ideas.isLoading && <Skeleton className="h-24 w-full" />}
      {ideas.data && list.length < 2 && (
        <EmptyState
          icon={GitCompareArrows}
          title="You need two ideas to compare"
          description="Validate another idea or run Discover, then come back."
          action={
            <Button asChild>
              <Link to="/validate">
                <FlaskConical /> Validate an idea
              </Link>
            </Button>
          }
        />
      )}

      {list.length >= 2 && (
        <>
          <Card className="mb-6 p-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Idea A" htmlFor="cmp-a">
                <Select id="cmp-a" value={a} onChange={(e) => set("a", e.target.value)}>
                  <option value="">Choose an idea...</option>
                  {list.map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.title}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Idea B" htmlFor="cmp-b" error={same ? "Pick two different ideas." : undefined}>
                <Select id="cmp-b" value={b} onChange={(e) => set("b", e.target.value)}>
                  <option value="">Choose an idea...</option>
                  {list.map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.title}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
          </Card>

          {!ready && !same && (
            <EmptyState icon={GitCompareArrows} title="Choose two ideas" description="Select Idea A and Idea B above to compare them." />
          )}
          {ready && compare.isLoading && (
            <div className="space-y-4" aria-busy>
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-80 w-full" />
            </div>
          )}
          {ready && compare.isError && <ErrorState error={compare.error} onRetry={() => compare.refetch()} title="Could not compare these ideas" />}
          {ready && compare.data && <CompareView data={compare.data} />}
        </>
      )}
    </div>
  );
}
