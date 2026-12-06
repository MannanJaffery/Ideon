import * as React from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Brain,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Database,
  Gauge,
  Radar as RadarIcon,
  RefreshCw,
  ScrollText,
  Server,
  ShieldAlert,
  Wrench,
  XCircle,
  Zap,
} from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";
import { api, errorMessage, type AgentOps, type ServiceHealth, type TraceRecord } from "../../api";
import { NicheChip } from "../../components/NicheTrend";
import { EmptyState, ErrorState, PageHeader } from "../../components/states";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../../components/ui/card";
import { Field, Input, Select } from "../../components/ui/form";
import { Progress, Skeleton } from "../../components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/tabs";
import { fmtMs, fmtPct, fmtUsd, timeAgo, titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";
import { useIdeas } from "../history/HistoryPage";

const REFRESH_MS = 15_000;

function Stat({ icon: Icon, label, value, hint, tone }: { icon: React.ComponentType<{ className?: string }>; label: string; value: React.ReactNode; hint?: string; tone?: "warn" | "ok" }) {
  return (
    <Card className="p-4">
      <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        <Icon className="size-4" aria-hidden /> {label}
      </div>
      <p className={cn("mt-1.5 font-mono text-2xl font-semibold tabular-nums", tone === "warn" && "text-warning", tone === "ok" && "text-success")}>{value}</p>
      {hint && <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>}
    </Card>
  );
}

function QueryBoundary({ q, children, rows = 3 }: { q: { isLoading: boolean; isError: boolean; error: unknown; refetch: () => unknown }; children: React.ReactNode; rows?: number }) {
  if (q.isLoading)
    return (
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy>
        {Array.from({ length: rows }).map((_, i) => (
          <Skeleton key={i} className="h-24 w-full" />
        ))}
      </div>
    );
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return <>{children}</>;
}

/* ---------- Health ---------- */
const STATUS_META = {
  ok: { label: "Operational", icon: CheckCircle2, cls: "border-success-border bg-success-soft text-success", dot: "bg-success" },
  degraded: { label: "Degraded", icon: CircleAlert, cls: "border-warning-border bg-warning-soft text-warning", dot: "bg-warning" },
  down: { label: "Down", icon: XCircle, cls: "border-danger-border bg-danger-soft text-danger", dot: "bg-danger" },
} as const;

function ServiceTile({ s }: { s: ServiceHealth }) {
  const m = STATUS_META[s.status] ?? STATUS_META.down;
  return (
    <li className={cn("space-y-1 rounded-lg border p-3", m.cls)} data-testid="service-tile" data-status={s.status}>
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-slate-900">{s.name}</span>
        <span className="inline-flex items-center gap-1 text-xs font-medium">
          <m.icon className="size-3.5" aria-hidden /> {m.label}
        </span>
      </div>
      <p className="font-mono text-xs text-slate-700">{s.latency_ms != null ? `${s.latency_ms}ms` : "no latency"}</p>
      {s.url && <p className="truncate font-mono text-[11px] text-slate-600">{s.url}</p>}
      {s.error && <p className="text-xs font-medium">{s.error}</p>}
    </li>
  );
}

function HealthTab() {
  const q = useQuery({ queryKey: ["system", "status"], queryFn: api.systemStatus, refetchInterval: REFRESH_MS });
  const d = q.data;
  const total = (d?.cache_hits ?? 0) + (d?.cache_misses ?? 0);
  const down = d?.services.filter((s) => s.status === "down").length ?? 0;
  const degraded = d?.services.filter((s) => s.status === "degraded").length ?? 0;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        {d && (
          <Badge variant={down ? "danger" : degraded ? "warning" : "success"}>
            {down ? `${down} service${down > 1 ? "s" : ""} down` : degraded ? `${degraded} degraded` : "All services operational"}
          </Badge>
        )}
        <span className="text-xs text-muted-foreground">
          {q.dataUpdatedAt ? `Updated ${timeAgo(new Date(q.dataUpdatedAt).toISOString())} · ` : ""}Refreshes every {REFRESH_MS / 1000}s
        </span>
        <Button variant="outline" size="sm" className="ml-auto" onClick={() => q.refetch()} loading={q.isFetching}>
          {!q.isFetching && <RefreshCw />} Refresh
        </Button>
      </div>
      <QueryBoundary q={q} rows={6}>
        {d && (
          <>
            <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Service health matrix">
              {d.services.map((s) => (
                <ServiceTile key={s.name} s={s} />
              ))}
            </ul>
            <Card className="p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span className="flex items-center gap-2 font-medium">
                  <Zap className="size-4 text-muted-foreground" aria-hidden /> LLM response cache
                </span>
                <span className="font-mono text-xs text-slate-700">
                  {d.cache_hits} hits / {d.cache_misses} misses ({total ? fmtPct(d.cache_hits / total) : "no traffic"})
                </span>
              </div>
              <Progress value={total ? (d.cache_hits / total) * 100 : 0} className="mt-3" aria-label="Cache hit ratio" />
            </Card>
          </>
        )}
      </QueryBoundary>
    </div>
  );
}

/* ---------- Knowledge base + scout ---------- */
const SCOUT_SOURCES = ["hackernews", "reddit", "github", "producthunt", "yc"];

function ScoutPanel() {
  const qc = useQueryClient();
  const [sources, setSources] = React.useState<string[]>(["hackernews", "github", "yc"]);
  const [limit, setLimit] = React.useState(10);
  const m = useMutation({
    mutationFn: () => api.runScout(sources, limit),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["system", "kb"] });
      qc.invalidateQueries({ queryKey: ["system", "agentops"] });
      toast.success(`Scout finished: ${r.ingested} ingested`, { description: `${r.fetched} fetched` });
    },
    onError: (e) => toast.error("Scout failed", { description: errorMessage(e) }),
  });
  const errs = Object.entries(m.data?.errors ?? {});
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <RadarIcon className="size-4 text-muted-foreground" aria-hidden /> Run scout
        </CardTitle>
        <CardDescription>Fetch fresh posts from selected sources into the knowledge base.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <fieldset className="flex flex-wrap gap-2" disabled={m.isPending}>
          <legend className="sr-only">Sources</legend>
          {SCOUT_SOURCES.map((s) => {
            const on = sources.includes(s);
            return (
              <label
                key={s}
                className={cn(
                  "inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1.5 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
                  on ? "border-primary bg-primary-soft text-primary-soft-foreground" : "bg-card hover:bg-muted",
                )}
              >
                <input
                  type="checkbox"
                  className="sr-only"
                  checked={on}
                  onChange={() => setSources((cur) => (on ? cur.filter((x) => x !== s) : [...cur, s]))}
                />
                {s}
              </label>
            );
          })}
        </fieldset>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Items per source" htmlFor="scout-limit" className="w-40">
            <Input
              id="scout-limit"
              type="number"
              min={1}
              max={100}
              value={limit}
              onChange={(e) => setLimit(Math.max(1, Math.min(100, Number(e.target.value) || 1)))}
            />
          </Field>
          <Button onClick={() => m.mutate()} loading={m.isPending} disabled={sources.length === 0}>
            Run scout
          </Button>
        </div>

        {m.isPending && (
          <div role="status" className="space-y-2" data-testid="scout-progress">
            <p className="text-sm text-muted-foreground">Fetching from {sources.join(", ")}...</p>
            <ul className="space-y-1.5">
              {sources.map((s) => (
                <li key={s} className="flex items-center gap-2 text-sm">
                  <RefreshCw className="size-3.5 animate-spin text-primary" aria-hidden /> {s}
                </li>
              ))}
            </ul>
            <div className="h-1.5 overflow-hidden rounded-full bg-slate-200">
              <div className="h-full w-1/3 animate-[ideon-indeterminate_1.4s_ease-in-out_infinite] rounded-full bg-primary" />
            </div>
          </div>
        )}
        {m.data && (
          <div role="status" className="space-y-2 rounded-lg border bg-muted/50 p-3 text-sm" data-testid="scout-result">
            <p>
              <strong className="font-mono">{m.data.fetched}</strong> fetched, <strong className="font-mono">{m.data.ingested}</strong> ingested.
            </p>
            {errs.length > 0 && (
              <ul className="space-y-1">
                {errs.map(([src, e]) => (
                  <li key={src} className="flex gap-2 text-warning">
                    <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                    <span>
                      <strong>{src}</strong>: {e}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function KbTab() {
  const q = useQuery({ queryKey: ["system", "kb"], queryFn: api.systemKb });
  const s = q.data?.stats;
  const sources = Object.entries(s?.by_source ?? {})
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count);
  const fresh = s?.freshness_ratio;
  return (
    <div className="space-y-6">
      <QueryBoundary q={q} rows={4}>
        {q.data && (
          <>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Stat icon={Database} label="Cards" value={s?.total_cards?.toLocaleString() ?? "-"} hint={`${s?.total_chunks?.toLocaleString() ?? "-"} chunks`} />
              <Stat icon={Activity} label="Ingestion runs" value={s?.ingestion_runs ?? "-"} hint={`Last: ${timeAgo(s?.last_ingest_at)}`} />
              <Stat icon={Gauge} label="Freshness" value={fresh != null ? fmtPct(fresh) : "-"} hint="Share of cards that are recent" tone={fresh != null && fresh < 0.5 ? "warn" : "ok"} />
              <Stat icon={Server} label="Niches covered" value={s?.niches_covered ?? q.data.niches.length} />
            </div>

            <div className="grid gap-6 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>Cards by source</CardTitle>
                </CardHeader>
                <CardContent>
                  {sources.length === 0 ? (
                    <EmptyState title="No sources yet" description="Run a scout to ingest cards." className="border-0 py-6" />
                  ) : (
                    <div role="img" aria-label={`Cards by source: ${sources.map((x) => `${x.name} ${x.count}`).join(", ")}`} className="h-56">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={sources} layout="vertical" margin={{ left: 8, right: 16 }}>
                          <CartesianGrid horizontal={false} stroke="#e2e8f0" />
                          <XAxis type="number" tick={{ fontSize: 11, fill: "#475569" }} />
                          <YAxis type="category" dataKey="name" width={88} interval={0} tick={{ fontSize: 12, fill: "#334155" }} />
                          <RTooltip cursor={{ fill: "#f1f5f9" }} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                          <Bar dataKey="count" fill="#4f46e5" radius={[0, 4, 4, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                </CardContent>
              </Card>
              <ScoutPanel />
            </div>

            <Card>
              <CardHeader>
                <CardTitle>Niches &amp; trends</CardTitle>
                <CardDescription>Mentions per month and slope, computed from the knowledge base.</CardDescription>
              </CardHeader>
              <CardContent>
                {q.data.niches.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No niches analysed yet.</p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {q.data.niches.map((n) => (
                      <NicheChip key={n.name} niche={n} />
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </>
        )}
      </QueryBoundary>
    </div>
  );
}

/* ---------- AgentOps ---------- */
function DriftCard({ drift }: { drift: AgentOps["latest_drift"] }) {
  if (!drift) return <EmptyState icon={Activity} title="No drift check yet" description="The nightly drift job has not reported." className="py-8" />;
  const status = String((drift as { status?: unknown }).status ?? "unknown");
  const bad = /alert|drift|fail|bad/i.test(status);
  return (
    <div className="space-y-3" data-testid="drift-card">
      <Badge variant={bad ? "danger" : status === "ok" ? "success" : "neutral"}>{bad ? <ShieldAlert aria-hidden /> : <CheckCircle2 aria-hidden />} {status}</Badge>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        {Object.entries(drift)
          .filter(([k]) => k !== "status")
          .map(([k, v]) => (
            <React.Fragment key={k}>
              <dt className="text-muted-foreground">{titleCase(k)}</dt>
              <dd className="break-words font-mono text-xs">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
            </React.Fragment>
          ))}
      </dl>
    </div>
  );
}

function AgentOpsTab() {
  const q = useQuery({ queryKey: ["system", "agentops"], queryFn: api.systemAgentOps, refetchInterval: 30_000 });
  const d = q.data;
  const latency = Object.entries(d?.agent_avg_latency_ms ?? {}).map(([agent, ms]) => ({ agent, ms })).sort((a, b) => b.ms - a.ms);
  return (
    <QueryBoundary q={q} rows={6}>
      {d && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
            <Stat icon={Activity} label="Runs" value={d.total_runs} hint={`${d.total_steps} steps`} />
            <Stat icon={Gauge} label="Cost per verdict" value={fmtUsd(d.cost_per_verdict_usd)} />
            <Stat icon={Activity} label="Avg latency" value={fmtMs(d.avg_latency_ms)} />
            <Stat icon={Zap} label="Cache hit rate" value={fmtPct(d.cache_hit_rate)} tone="ok" />
            <Stat icon={XCircle} label="Errors" value={d.errors} tone={d.errors ? "warn" : "ok"} />
            <Stat icon={Wrench} label="Fallbacks" value={d.fallbacks ?? "-"} hint="Model or tool fallbacks used" />
            <Stat icon={CheckCircle2} label="Approvals" value={d.approvals ?? "-"} hint="Human approvals requested" />
            <Stat icon={ShieldAlert} label="Blocked injections" value={d.blocked_injections ?? "-"} hint="Prompt-injection attempts stopped" tone={d.blocked_injections ? "warn" : undefined} />
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Average latency per agent</CardTitle>
              </CardHeader>
              <CardContent>
                {latency.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No agent latency recorded yet.</p>
                ) : (
                  <div role="img" aria-label={`Average latency per agent: ${latency.map((x) => `${x.agent} ${x.ms}ms`).join(", ")}`} className="h-64" style={{ height: Math.max(256, latency.length * 30 + 40) }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={latency} layout="vertical" margin={{ left: 8, right: 16 }}>
                        <CartesianGrid horizontal={false} stroke="#e2e8f0" />
                        <XAxis type="number" tick={{ fontSize: 11, fill: "#475569" }} unit="ms" />
                        <YAxis type="category" dataKey="agent" width={110} interval={0} tick={{ fontSize: 12, fill: "#334155" }} />
                        <RTooltip cursor={{ fill: "#f1f5f9" }} formatter={(v) => `${v}ms`} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                        <Bar dataKey="ms" fill="#0d9488" radius={[0, 4, 4, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Drift status</CardTitle>
                <CardDescription>Latest check of scorer outputs against the reference distribution.</CardDescription>
              </CardHeader>
              <CardContent>
                <DriftCard drift={d.latest_drift} />
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </QueryBoundary>
  );
}

/* ---------- Registry ---------- */
function RegistryTable({ title, rows }: { title: string; rows: Array<{ name: string; version: string; sha: string }> }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        {rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">None registered.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="py-1.5 pr-3 font-medium">Name</th>
                <th className="px-3 py-1.5 font-medium">Version</th>
                <th className="py-1.5 pl-3 font-medium">SHA</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name} className="border-t">
                  <td className="py-1.5 pr-3 font-medium">{titleCase(r.name)}</td>
                  <td className="px-3 font-mono text-xs">{r.version}</td>
                  <td className="py-1.5 pl-3 font-mono text-xs text-muted-foreground">{r.sha}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}

function RegistryTab() {
  const q = useQuery({ queryKey: ["system", "registry"], queryFn: api.registry });
  return (
    <QueryBoundary q={q} rows={2}>
      {q.data && (
        <div className="grid gap-6 lg:grid-cols-2">
          <RegistryTable title="Prompts" rows={q.data.prompts} />
          <RegistryTable title="Scoring rubrics" rows={q.data.rubrics} />
        </div>
      )}
    </QueryBoundary>
  );
}

/* ---------- Trace viewer ---------- */
function TraceRow({ r }: { r: TraceRecord }) {
  const [open, setOpen] = React.useState(false);
  const pretty = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v, null, 2));
  return (
    <>
      <tr className="border-t align-top" data-testid="trace-row">
        <td className="py-2 pr-2">
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            aria-label={`${open ? "Collapse" : "Expand"} step ${r.step_id}`}
            className="rounded p-0.5 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
          >
            <ChevronRight className={cn("size-4 transition-transform", open && "rotate-90")} />
          </button>
        </td>
        <td className="px-2 py-2 font-mono text-xs">{r.step_id}</td>
        <td className="px-2 py-2 font-medium">{titleCase(r.agent)}</td>
        <td className="px-2 py-2">
          <Badge variant={r.kind === "llm_call" ? "default" : r.kind === "tool_call" ? "info" : "neutral"}>{r.kind.replace("_", " ")}</Badge>
        </td>
        <td className="px-2 py-2 font-mono text-xs">{r.tool ?? r.model ?? "-"}</td>
        <td className="px-2 py-2 text-right font-mono text-xs">
          {r.tokens_in || r.tokens_out ? `${r.tokens_in ?? 0}/${r.tokens_out ?? 0}` : "-"}
        </td>
        <td className="px-2 py-2 text-right font-mono text-xs">{fmtMs(r.latency_ms)}</td>
        <td className="px-2 py-2 text-right font-mono text-xs">{r.cost_usd ? fmtUsd(r.cost_usd) : "-"}</td>
        <td className="px-2 py-2">
          {r.cache_hit && <Badge variant="success">cache</Badge>}
          {r.error && <Badge variant="danger">error</Badge>}
          {!!r.retries && <Badge variant="warning">{r.retries} {r.retries === 1 ? "retry" : "retries"}</Badge>}
        </td>
      </tr>
      {open && (
        <tr className="bg-muted/40">
          <td />
          <td colSpan={8} className="space-y-2 px-2 py-3">
            {r.error && <p className="text-sm font-medium text-danger">{r.error}</p>}
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <p className="mb-1 text-xs font-medium text-muted-foreground">Input</p>
                <pre className="max-h-48 overflow-auto rounded-md bg-card p-2 font-mono text-[11px]">{pretty(r.input) || "-"}</pre>
              </div>
              <div>
                <p className="mb-1 text-xs font-medium text-muted-foreground">Output</p>
                <pre className="max-h-48 overflow-auto rounded-md bg-card p-2 font-mono text-[11px]">{pretty(r.output) || "-"}</pre>
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

function TraceTab() {
  const [params, setParams] = useSearchParams();
  const runParam = params.get("run") ?? "";
  const [draft, setDraft] = React.useState(runParam);
  const ideas = useIdeas();
  const runIds = Array.from(new Set((ideas.data ?? []).map((i) => i.latest_verdict?.run_id).filter(Boolean))) as string[];
  const q = useQuery({ queryKey: ["system", "trace", runParam], queryFn: () => api.runTrace(runParam), enabled: !!runParam });

  const load = (id: string) => {
    const next = new URLSearchParams(params);
    next.set("tab", "trace");
    if (id) next.set("run", id.trim());
    else next.delete("run");
    setParams(next, { replace: true });
  };
  const rows = q.data ?? [];
  const totals = rows.reduce(
    (a, r) => ({ cost: a.cost + (r.cost_usd ?? 0), tin: a.tin + (r.tokens_in ?? 0), tout: a.tout + (r.tokens_out ?? 0), lat: a.lat + (r.latency_ms ?? 0), hits: a.hits + (r.cache_hit ? 1 : 0) }),
    { cost: 0, tin: 0, tout: 0, lat: 0, hits: 0 },
  );
  return (
    <div className="space-y-6">
      <Card className="p-4">
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            load(draft);
          }}
        >
          <Field label="Run id" htmlFor="trace-run" className="flex-1" hint="Paste a run id, or choose one from your recent verdicts.">
            <Input id="trace-run" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="run_ab12cd34" className="font-mono" />
          </Field>
          {runIds.length > 0 && (
            <Field label="Recent runs" htmlFor="trace-recent" className="sm:w-56">
              <Select
                id="trace-recent"
                value=""
                onChange={(e) => {
                  setDraft(e.target.value);
                  load(e.target.value);
                }}
              >
                <option value="">Choose...</option>
                {runIds.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Button type="submit" disabled={!draft.trim()}>
            Load trace
          </Button>
        </form>
      </Card>

      {!runParam && <EmptyState icon={ScrollText} title="No run selected" description="Load a run id to inspect every agent, tool and model step with tokens, latency and cost." />}
      {runParam && q.isLoading && <Skeleton className="h-64 w-full" />}
      {runParam && q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the trace" />}
      {runParam && q.data && rows.length === 0 && <EmptyState title="Empty trace" description="No steps were recorded for this run." />}
      {rows.length > 0 && (
        <Card className="overflow-hidden">
          <div className="flex flex-wrap gap-x-6 gap-y-1 border-b p-4 text-xs text-muted-foreground" data-testid="trace-totals">
            <span>
              Steps <strong className="font-mono text-foreground">{rows.length}</strong>
            </span>
            <span>
              Tokens <strong className="font-mono text-foreground">{totals.tin}/{totals.tout}</strong>
            </span>
            <span>
              Latency <strong className="font-mono text-foreground">{fmtMs(totals.lat)}</strong>
            </span>
            <span>
              Cost <strong className="font-mono text-foreground">{fmtUsd(totals.cost)}</strong>
            </span>
            <span>
              Cache hits <strong className="font-mono text-foreground">{totals.hits}</strong>
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[44rem] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted-foreground">
                  <th className="w-8" />
                  <th className="px-2 py-2 font-medium">#</th>
                  <th className="px-2 py-2 font-medium">Agent</th>
                  <th className="px-2 py-2 font-medium">Kind</th>
                  <th className="px-2 py-2 font-medium">Tool / model</th>
                  <th className="px-2 py-2 text-right font-medium">Tokens in/out</th>
                  <th className="px-2 py-2 text-right font-medium">Latency</th>
                  <th className="px-2 py-2 text-right font-medium">Cost</th>
                  <th className="px-2 py-2 font-medium">Flags</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <TraceRow key={r.step_id} r={r} />
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}

export default function SystemPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "health";
  return (
    <div>
      <PageHeader title="System & Ops" description="Everything the backend is doing: service health, knowledge base, agent operations, registries and per-run traces." />
      <Tabs value={tab} onValueChange={(v) => setParams((p) => { const n = new URLSearchParams(p); n.set("tab", v); return n; }, { replace: true })}>
        <TabsList aria-label="System sections">
          <TabsTrigger value="health">
            <Server /> Health
          </TabsTrigger>
          <TabsTrigger value="kb">
            <Database /> Knowledge base
          </TabsTrigger>
          <TabsTrigger value="ops">
            <Brain /> AgentOps
          </TabsTrigger>
          <TabsTrigger value="registry">
            <ScrollText /> Prompts &amp; rubrics
          </TabsTrigger>
          <TabsTrigger value="trace">
            <Activity /> Run trace
          </TabsTrigger>
        </TabsList>
        <TabsContent value="health">
          <HealthTab />
        </TabsContent>
        <TabsContent value="kb">
          <KbTab />
        </TabsContent>
        <TabsContent value="ops">
          <AgentOpsTab />
        </TabsContent>
        <TabsContent value="registry">
          <RegistryTab />
        </TabsContent>
        <TabsContent value="trace">
          <TraceTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}
