import * as React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { FlaskConical, GitCompareArrows, History as HistoryIcon, Search } from "lucide-react";
import { api, type IdeaSummary, type IdeaVersion } from "../../api";
import { EmptyState, ErrorState, PageHeader } from "../../components/states";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Input, Select } from "../../components/ui/form";
import { Skeleton } from "../../components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/tabs";
import { fmtDate } from "../../lib/format";
import { cn } from "../../lib/utils";
import { VerdictBadge } from "../verdict/VerdictBadge";
import { VerdictWorkspace, versionsKey } from "../verdict/VerdictWorkspace";

export const ideasKey = ["ideas"] as const;
export const useIdeas = () => useQuery({ queryKey: ideasKey, queryFn: api.listIdeas });

function VersionTimeline({ ideaId }: { ideaId: string }) {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: versionsKey(ideaId),
    queryFn: () => api.ideaVersions(ideaId),
  });
  if (isLoading) return <Skeleton className="h-40 w-full" />;
  if (isError) return <ErrorState error={error} onRetry={() => refetch()} />;
  const versions: IdeaVersion[] = [...(data ?? [])].sort((a, b) => b.version - a.version);
  if (!versions.length) return <EmptyState title="No versions yet" />;
  return (
    <ol className="relative space-y-4 border-l pl-6" data-testid="version-timeline">
      {versions.map((v, i) => {
        const prev = versions[i + 1];
        const delta = v.verdict && prev?.verdict ? v.verdict.score - prev.verdict.score : null;
        return (
          <li key={v.version} className="relative" data-testid="version-item">
            <span className="absolute -left-[1.95rem] top-1.5 grid size-4 place-items-center rounded-full border-2 border-primary bg-card" />
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-sm font-semibold">v{v.version}</span>
              {v.verdict && <VerdictBadge verdict={v.verdict.verdict} />}
              {v.verdict && <span className="font-mono text-xs">{v.verdict.score.toFixed(1)}</span>}
              {delta != null && delta !== 0 && (
                <span className={cn("font-mono text-xs font-semibold", delta > 0 ? "text-success" : "text-danger")}>
                  {delta > 0 ? "+" : ""}
                  {delta.toFixed(1)}
                </span>
              )}
              <span className="ml-auto text-xs text-muted-foreground">{fmtDate(v.created_at)}</span>
            </div>
            <p className="mt-1 text-sm text-slate-700">{v.change ?? (v.version === 1 ? "Initial validation" : "New version")}</p>
            <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{v.text}</p>
          </li>
        );
      })}
    </ol>
  );
}

function IdeaRow({
  idea,
  active,
  checked,
  canCheck,
  onSelect,
  onToggle,
}: {
  idea: IdeaSummary;
  active: boolean;
  checked: boolean;
  canCheck: boolean;
  onSelect: () => void;
  onToggle: () => void;
}) {
  return (
    <li
      className={cn(
        "flex items-start gap-3 rounded-lg border bg-card p-3 transition-colors",
        active ? "border-primary ring-1 ring-primary" : "hover:bg-muted/60",
      )}
      data-testid="idea-row"
    >
      <input
        type="checkbox"
        className="mt-1 size-4 accent-indigo-600"
        checked={checked}
        disabled={!checked && !canCheck}
        onChange={onToggle}
        aria-label={`Select ${idea.title} for comparison`}
      />
      <button type="button" onClick={onSelect} className="min-w-0 flex-1 space-y-1.5 text-left focus-visible:outline-2 focus-visible:outline-ring" aria-current={active}>
        <span className="line-clamp-2 block text-sm font-semibold leading-snug">{idea.title}</span>
        <span className="flex flex-wrap items-center gap-1.5">
          {idea.latest_verdict && <VerdictBadge verdict={idea.latest_verdict.verdict} />}
          {idea.latest_verdict && <span className="font-mono text-xs">{idea.latest_verdict.score.toFixed(1)}</span>}
          <Badge variant="neutral">{idea.source === "generated" ? "Generated" : "Own"}</Badge>
          <span className="font-mono text-[11px] text-muted-foreground">v{idea.latest_version}</span>
        </span>
        <span className="block text-[11px] text-muted-foreground">{fmtDate(idea.created_at)}</span>
      </button>
    </li>
  );
}

export default function HistoryPage() {
  const [params, setParams] = useSearchParams();
  const { data, isLoading, isError, error, refetch } = useIdeas();
  const [q, setQ] = React.useState("");
  const [source, setSource] = React.useState("all");
  const [picked, setPicked] = React.useState<string[]>([]);
  const selectedId = params.get("idea");

  const ideas = React.useMemo(
    () =>
      (data ?? []).filter(
        (i) => (source === "all" || i.source === source) && i.title.toLowerCase().includes(q.trim().toLowerCase()),
      ),
    [data, q, source],
  );
  const selected = (data ?? []).find((i) => i.id === selectedId);

  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length < 2 ? [...p, id] : p));

  return (
    <div>
      <PageHeader
        title="History"
        description="Every idea you validated or discovered, with its latest verdict and full version timeline."
        actions={
          <Button asChild variant="outline">
            <Link to="/validate">
              <FlaskConical /> Validate new idea
            </Link>
          </Button>
        }
      />

      {isLoading && (
        <div className="grid gap-6 lg:grid-cols-[22rem_1fr]" aria-busy>
          <div className="space-y-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-24 w-full" />
            ))}
          </div>
          <Skeleton className="h-96 w-full" />
        </div>
      )}
      {isError && <ErrorState error={error} onRetry={() => refetch()} title="Could not load your ideas" />}
      {data && data.length === 0 && (
        <EmptyState
          icon={HistoryIcon}
          title="No ideas yet"
          description="Validate your own idea or run Discover. Each verdict is saved here with its versions."
          action={
            <Button asChild>
              <Link to="/validate">Validate an idea</Link>
            </Button>
          }
        />
      )}

      {data && data.length > 0 && (
        <div className="grid items-start gap-6 lg:grid-cols-[22rem_minmax(0,1fr)]">
          <div className="space-y-3">
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
                <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search ideas" className="pl-8" aria-label="Search ideas" />
              </div>
              <Select value={source} onChange={(e) => setSource(e.target.value)} className="w-32" aria-label="Filter by source">
                <option value="all">All</option>
                <option value="own">Own</option>
                <option value="generated">Generated</option>
              </Select>
            </div>

            <div
              className={cn(
                "flex flex-wrap items-center justify-between gap-2 rounded-lg border p-2.5 text-sm",
                picked.length === 2 ? "border-primary bg-primary-soft" : "bg-card",
              )}
            >
              <span className="text-muted-foreground">
                {picked.length === 2 ? "Ready to compare" : `Select two ideas to compare (${picked.length}/2)`}
              </span>
              {picked.length === 2 ? (
                <Button asChild size="sm">
                  <Link to={`/compare?a=${encodeURIComponent(picked[0])}&b=${encodeURIComponent(picked[1])}`}>
                    <GitCompareArrows /> Compare
                  </Link>
                </Button>
              ) : null}
            </div>

            {ideas.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">No ideas match your filters.</p>
            ) : (
              <ul className="space-y-2" aria-label="Ideas">
                {ideas.map((i) => (
                  <IdeaRow
                    key={i.id}
                    idea={i}
                    active={i.id === selectedId}
                    checked={picked.includes(i.id)}
                    canCheck={picked.length < 2}
                    onSelect={() => setParams({ idea: i.id })}
                    onToggle={() => toggle(i.id)}
                  />
                ))}
              </ul>
            )}
          </div>

          <div className="min-w-0">
            {selected ? (
              <Tabs defaultValue="verdict" key={selected.id}>
                <div className="mb-3 flex flex-wrap items-center gap-3">
                  <h2 className="min-w-0 flex-1 text-lg font-semibold leading-tight">{selected.title}</h2>
                  <TabsList>
                    <TabsTrigger value="verdict">Verdict</TabsTrigger>
                    <TabsTrigger value="versions">Versions ({selected.latest_version})</TabsTrigger>
                  </TabsList>
                </div>
                <TabsContent value="verdict">
                  <VerdictWorkspace ideaId={selected.id} title={undefined} />
                </TabsContent>
                <TabsContent value="versions">
                  <Card className="p-5">
                    <VersionTimeline ideaId={selected.id} />
                  </Card>
                </TabsContent>
              </Tabs>
            ) : (
              <EmptyState
                icon={HistoryIcon}
                title="Select an idea"
                description="Pick an idea on the left to see its verdict, evidence and version history."
                className="min-h-72"
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
