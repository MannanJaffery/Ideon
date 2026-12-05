import * as React from "react";
import {
  AlertTriangle,
  Ban,
  Brain,
  CheckCircle2,
  ChevronRight,
  CircleDot,
  Flag,
  GitBranch,
  HelpCircle,
  Loader2,
  Radio,
  ShieldQuestion,
  Square,
  Wrench,
  Zap,
} from "lucide-react";
import { toast } from "sonner";
import { api, errorMessage, isTerminal, type Run, type RunEvent } from "../../api";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Progress, Skeleton, Tooltip } from "../../components/ui/misc";
import { ErrorState } from "../../components/states";
import { fmtMs, fmtUsd, titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";
import { buildStageSteps, STAGE_DESCRIPTIONS, STAGE_LABELS, STATUS_LABELS } from "./stages";
import { useRun, type Connection } from "./useRun";
import { RunInteractions } from "./RunInteractions";

const STATUS_VARIANT: Record<string, "default" | "success" | "warning" | "danger" | "neutral" | "info"> = {
  running: "default",
  waiting_clarification: "warning",
  waiting_approval: "warning",
  completed: "success",
  failed: "danger",
  declined: "neutral",
  cancelled: "neutral",
};

const EVENT_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  stage: Flag,
  tool_call: Wrench,
  llm_call: Brain,
  decision: GitBranch,
  clarify: HelpCircle,
  approval: ShieldQuestion,
  result: CheckCircle2,
  error: AlertTriangle,
  done: CircleDot,
};

const EVENT_TONE: Record<string, string> = {
  stage: "bg-primary-soft text-primary",
  tool_call: "bg-info-soft text-info",
  llm_call: "bg-violet-50 text-violet-700",
  decision: "bg-slate-100 text-slate-700",
  clarify: "bg-warning-soft text-warning",
  approval: "bg-warning-soft text-warning",
  result: "bg-success-soft text-success",
  error: "bg-danger-soft text-danger",
  done: "bg-slate-100 text-slate-700",
};

function useNow(active: boolean, intervalMs = 1000) {
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    if (!active) return;
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [active, intervalMs]);
  return now;
}

function fmtElapsed(ms: number) {
  const s = Math.max(0, Math.floor(ms / 1000));
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

export function ConnectionIndicator({ connection, finished }: { connection: Connection; finished: boolean }) {
  if (finished) return null;
  const map: Record<Connection, { label: string; tone: string; pulse?: boolean }> = {
    idle: { label: "Idle", tone: "text-muted-foreground" },
    connecting: { label: "Connecting", tone: "text-muted-foreground", pulse: true },
    live: { label: "Live", tone: "text-success", pulse: true },
    reconnecting: { label: "Reconnecting...", tone: "text-warning", pulse: true },
    polling: { label: "Polling (stream unavailable)", tone: "text-warning" },
    closed: { label: "Stream closed", tone: "text-muted-foreground" },
  };
  const m = map[connection];
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-xs font-medium", m.tone)} data-testid="connection-indicator">
      <Radio className={cn("size-3.5", m.pulse && "animate-[ideon-pulse-dot_1.4s_ease-in-out_infinite]")} aria-hidden />
      {m.label}
    </span>
  );
}

function Meta({ children, title, mono = true }: { children: React.ReactNode; title?: string; mono?: boolean }) {
  return (
    <span
      title={title}
      className={cn("inline-flex items-center rounded bg-muted px-1.5 py-0.5 text-[11px] text-slate-700", mono && "font-mono")}
    >
      {children}
    </span>
  );
}

export function RunEventRow({ event, startMs }: { event: RunEvent; startMs: number }) {
  const Icon = EVENT_ICON[event.type] ?? CircleDot;
  const t = new Date(event.ts).getTime();
  const offset = Number.isNaN(t) ? "" : `+${((t - startMs) / 1000).toFixed(1)}s`;
  const hasTokens = event.tokens_in != null || event.tokens_out != null;
  const hasPayload = event.payload && Object.keys(event.payload).length > 0;
  return (
    <li className="flex gap-3 py-2.5" data-testid="run-event" data-seq={event.seq} data-type={event.type}>
      <span className={cn("mt-0.5 grid size-7 shrink-0 place-items-center rounded-full", EVENT_TONE[event.type] ?? EVENT_TONE.done)}>
        <Icon className="size-3.5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {event.agent && <span className="text-sm font-semibold">{titleCase(event.agent)}</span>}
          {event.stage && (STAGE_LABELS[event.stage] ?? titleCase(event.stage)) !== titleCase(event.agent ?? "") && (
            <span className="rounded-full bg-primary-soft px-2 py-0.5 text-[11px] font-medium text-primary-soft-foreground">
              {STAGE_LABELS[event.stage] ?? titleCase(event.stage)}
            </span>
          )}
          <span className="text-[11px] uppercase tracking-wide text-muted-foreground">{event.type.replace("_", " ")}</span>
          {event.cache_hit && (
            <Badge variant="success" className="gap-1">
              <Zap aria-hidden /> Cache hit
            </Badge>
          )}
          <span className="ml-auto font-mono text-[11px] text-muted-foreground">
            #{event.seq} {offset}
          </span>
        </div>
        <p className="break-words text-sm text-slate-800">{event.message}</p>
        {(event.tool || event.model || hasTokens || event.latency_ms != null || event.cost_usd != null) && (
          <div className="flex flex-wrap gap-1.5">
            {event.tool && <Meta title="Tool">tool: {event.tool}</Meta>}
            {event.model && <Meta title="Model">{event.model}</Meta>}
            {hasTokens && (
              <Meta title="Tokens in / out">
                {event.tokens_in ?? 0} in / {event.tokens_out ?? 0} out
              </Meta>
            )}
            {event.latency_ms != null && <Meta title="Latency">{fmtMs(event.latency_ms)}</Meta>}
            {event.cost_usd != null && event.cost_usd > 0 && <Meta title="Cost of this step">{fmtUsd(event.cost_usd)}</Meta>}
          </div>
        )}
        {hasPayload && (
          <details className="group text-xs">
            <summary className="inline-flex cursor-pointer items-center gap-1 text-muted-foreground hover:text-foreground">
              <ChevronRight className="size-3 transition-transform group-open:rotate-90" aria-hidden /> Details
            </summary>
            <pre className="mt-1 max-h-48 overflow-auto rounded-md bg-slate-50 p-2 font-mono text-[11px] leading-snug text-slate-700">
              {JSON.stringify(event.payload, null, 2)}
            </pre>
          </details>
        )}
      </div>
    </li>
  );
}

function StageStepper({ steps }: { steps: ReturnType<typeof buildStageSteps> }) {
  return (
    <ol className="flex flex-wrap gap-1.5" aria-label="Pipeline stages">
      {steps.map((s) => (
        <li key={s.stage}>
          <Tooltip content={STAGE_DESCRIPTIONS[s.stage] ?? s.label}>
            <span
              data-state={s.state}
              className={cn(
                "inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium",
                s.state === "done" && "border-success-border bg-success-soft text-success",
                s.state === "active" && "border-primary/30 bg-primary-soft text-primary-soft-foreground",
                s.state === "pending" && "border-border bg-card text-muted-foreground",
              )}
            >
              {s.state === "done" && <CheckCircle2 className="size-3" aria-hidden />}
              {s.state === "active" && <Loader2 className="size-3 animate-spin" aria-hidden />}
              {s.label}
            </span>
          </Tooltip>
        </li>
      ))}
    </ol>
  );
}

export function SpendBar({ spent, budget }: { spent: number; budget: number }) {
  const pct = budget > 0 ? Math.min(100, (spent / budget) * 100) : 0;
  const hot = pct >= 85;
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between text-sm">
        <span className="font-medium">Spend</span>
        <span className="font-mono text-xs text-slate-700" data-testid="spend-text">
          {fmtUsd(spent)} <span className="text-muted-foreground">of {fmtUsd(budget, 2)} budget</span>
        </span>
      </div>
      <Progress
        value={pct}
        aria-label="Spend versus budget"
        indicatorClassName={hot ? "bg-warning" : "bg-primary"}
      />
    </div>
  );
}

interface LiveRunPanelProps {
  runId: string;
  className?: string;
  /** Called once when the run reaches a terminal status. */
  onFinished?: (run: Run) => void;
  /** Hide the heading (when the page already provides one). */
  title?: string;
}

/**
 * Reusable live view of a backend run: SSE timeline of every stage/tool/LLM call with model, tokens, latency,
 * cost and cache-hit badges, running spend vs. budget, cancel, and the clarify/approval interactions.
 */
export function LiveRunPanel({ runId, className, onFinished, title }: LiveRunPanelProps) {
  const { run, events, connection, isLoading, error, refetch } = useRun(runId);
  const status = run?.status;
  const finished = isTerminal(status);
  const now = useNow(!finished);
  const [cancelling, setCancelling] = React.useState(false);

  const finishedFired = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (run && isTerminal(run.status) && finishedFired.current !== run.run_id) {
      finishedFired.current = run.run_id;
      onFinished?.(run);
    }
  }, [run, onFinished]);

  const last = events[events.length - 1];
  const spent = Math.max(run?.cost_usd ?? 0, last?.total_cost_usd ?? 0);
  const budget = run?.budget_usd ?? last?.budget_usd ?? 0;
  const startMs = run?.started_at ? new Date(run.started_at).getTime() : events[0] ? new Date(events[0].ts).getTime() : now;
  const endMs = run?.finished_at ? new Date(run.finished_at).getTime() : now;
  const steps = React.useMemo(() => buildStageSteps(run?.workflow, events, finished), [run?.workflow, events, finished]);
  const cacheHits = events.filter((e) => e.cache_hit).length;
  const llmCalls = events.filter((e) => e.type === "llm_call").length;
  const toolCalls = events.filter((e) => e.type === "tool_call").length;

  // keep the newest event in view while running
  const logRef = React.useRef<HTMLDivElement>(null);
  const stick = React.useRef(true);
  React.useEffect(() => {
    const el = logRef.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [events.length]);

  const cancel = async () => {
    setCancelling(true);
    try {
      await api.cancelRun(runId);
      toast.info("Cancelling run...");
      refetch();
    } catch (e) {
      toast.error("Could not cancel the run", { description: errorMessage(e) });
    } finally {
      setCancelling(false);
    }
  };

  if (isLoading && !run && events.length === 0) {
    return (
      <Card className={cn("space-y-4 p-5", className)} aria-busy aria-label="Loading run">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-2 w-full" />
        <Skeleton className="h-24 w-full" />
      </Card>
    );
  }
  if (error && !run && events.length === 0) {
    return <ErrorState error={error} onRetry={() => refetch()} title="Could not load this run" className={className} />;
  }

  const active = !finished;
  return (
    <Card className={cn("overflow-hidden", className)} aria-label="Live run" data-testid="live-run-panel" data-status={status}>
      <div className="space-y-4 border-b p-5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-base font-semibold">{title ?? `${run?.workflow === "discover" ? "Discovery" : "Validation"} run`}</h2>
          <Badge variant={STATUS_VARIANT[status ?? "running"] ?? "default"} data-testid="run-status">
            {active && status === "running" && <Loader2 className="animate-spin" aria-hidden />}
            {STATUS_LABELS[status ?? "running"] ?? status}
          </Badge>
          <ConnectionIndicator connection={connection} finished={finished} />
          <span className="font-mono text-xs text-muted-foreground" title="Elapsed time">
            {fmtElapsed(endMs - startMs)}
          </span>
          <div className="ml-auto flex items-center gap-2">
            {active && (
              <Button variant="outline" size="sm" onClick={cancel} loading={cancelling} aria-label="Cancel run">
                <Square /> Cancel
              </Button>
            )}
          </div>
        </div>

        <SpendBar spent={spent} budget={budget} />
        <StageStepper steps={steps} />

        <dl className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
          <div className="flex gap-1.5">
            <dt>Events</dt>
            <dd className="font-mono text-foreground">{events.length}</dd>
          </div>
          <div className="flex gap-1.5">
            <dt>LLM calls</dt>
            <dd className="font-mono text-foreground">{llmCalls}</dd>
          </div>
          <div className="flex gap-1.5">
            <dt>Tool calls</dt>
            <dd className="font-mono text-foreground">{toolCalls}</dd>
          </div>
          <div className="flex gap-1.5">
            <dt>Cache hits</dt>
            <dd className="font-mono text-foreground">{cacheHits}</dd>
          </div>
        </dl>
      </div>

      {run && <RunInteractions run={run} onChanged={() => refetch()} />}

      {status === "failed" && (
        <div role="alert" className="flex items-start gap-3 border-b bg-danger-soft p-4 text-sm text-danger">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">The run failed</p>
            <p className="text-red-900/90">{run?.error || "An agent step failed. Nothing was saved. You can try again."}</p>
          </div>
        </div>
      )}
      {status === "declined" && (
        <div role="status" className="flex items-start gap-3 border-b bg-muted p-4 text-sm text-slate-700">
          <Ban className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">Expensive search declined</p>
            <p>You declined the extra spend, so the run stopped before using it. Start again and approve to run the deep search.</p>
          </div>
        </div>
      )}
      {status === "cancelled" && (
        <div role="status" className="flex items-start gap-3 border-b bg-muted p-4 text-sm text-slate-700">
          <Ban className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">Run cancelled</p>
            <p>Work stopped. Spend so far is shown above.</p>
          </div>
        </div>
      )}

      <div
        ref={logRef}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        className="max-h-[28rem] min-h-40 overflow-y-auto px-5"
        role="log"
        aria-live="polite"
        aria-label="Backend event timeline"
        tabIndex={0}
      >
        {events.length === 0 ? (
          <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" aria-hidden /> Waiting for the first event...
          </div>
        ) : (
          <ul className="divide-y">
            {events.map((e) => (
              <RunEventRow key={e.seq} event={e} startMs={startMs} />
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
