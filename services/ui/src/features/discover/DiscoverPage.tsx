import * as React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, FlaskConical, Lightbulb, Sparkles, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { api, errorMessage, DIMENSIONS, type DiscoverIdea, type DiscoverResult, type Run } from "../../api";
import { NicheChip } from "../../components/NicheTrend";
import { EmptyState, PageHeader } from "../../components/states";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Field, Input } from "../../components/ui/form";
import { fmtPct, titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";
import { LiveRunPanel } from "../runs/LiveRunPanel";
import { VerdictBadge } from "../verdict/VerdictBadge";

function isDiscoverResult(r: Run["result"]): r is DiscoverResult {
  return !!r && typeof r === "object" && Array.isArray((r as DiscoverResult).ideas);
}

interface DebateLine {
  agent?: string;
  text: string;
  dropped: boolean;
}

export function normalizeDebate(log: DiscoverIdea["debate_log"]): DebateLine[] {
  return (log ?? []).map((entry) => {
    if (typeof entry === "string") return { text: entry, dropped: /drop|reject|remov|discard/i.test(entry) };
    const text = entry.message ?? entry.text ?? entry.reason ?? "";
    const agent = entry.agent ?? entry.role;
    return {
      agent,
      text: entry.dropped && entry.reason && !text.includes(entry.reason) ? `${text} ${entry.reason}`.trim() : text,
      dropped: !!entry.dropped || /drop|reject|remov|discard/i.test(text),
    };
  });
}

export function IdeaResultCard({ idea, rank }: { idea: DiscoverIdea; rank: number }) {
  const [open, setOpen] = React.useState(false);
  const v = idea.verdict;
  const debate = normalizeDebate(idea.debate_log);
  const drops = debate.filter((d) => d.dropped);
  const failedGates = Object.entries(v.gates?.failure_reasons ?? {});
  const validateHref = `/validate?${new URLSearchParams({ title: idea.title, text: idea.text }).toString()}`;
  return (
    <Card className="p-5" data-testid="idea-card">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <span
          className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary-soft font-mono text-sm font-semibold text-primary-soft-foreground"
          aria-label={`Rank ${rank}`}
        >
          {rank}
        </span>
        <div className="min-w-0 flex-1 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold leading-tight">{idea.title}</h3>
            <VerdictBadge verdict={v.verdict} />
            {v.stability === "BORDERLINE" && <Badge variant="warning">Borderline</Badge>}
          </div>
          <p className="text-sm text-slate-700">{idea.text}</p>
          {v.reason && (
            <p className="rounded-md bg-muted px-3 py-2 text-sm text-slate-800">
              <span className="font-medium">Why: </span>
              {v.reason}
            </p>
          )}
          {failedGates.length > 0 && (
            <ul className="flex flex-wrap gap-1.5">
              {failedGates.map(([gate, why]) => (
                <li key={gate}>
                  <Badge variant="danger" title={why}>
                    <TriangleAlert aria-hidden /> {titleCase(gate)} gate: {why}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap gap-1.5">
            {DIMENSIONS.map((d) => {
              const s = v.scores?.find((x) => x.dimension === d);
              return s ? (
                <span key={d} className="rounded bg-muted px-2 py-0.5 text-[11px] text-slate-700">
                  {titleCase(d)} <span className="font-mono font-semibold">{s.score.toFixed(1)}</span>
                </span>
              ) : null;
            })}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span>
              Score <strong className="font-mono text-foreground">{v.score.toFixed(1)}</strong>/100
            </span>
            <span>
              Confidence <strong className="font-mono text-foreground">{fmtPct(v.confidence)}</strong>
            </span>
            {idea.estimated_hours != null && (
              <span>
                Est. <strong className="font-mono text-foreground">{idea.estimated_hours}h</strong>
              </span>
            )}
            <span>{idea.evidence_ids?.length ?? 0} evidence items</span>
          </div>

          {debate.length > 0 && (
            <div>
              <button
                type="button"
                onClick={() => setOpen((o) => !o)}
                aria-expanded={open}
                className="inline-flex items-center gap-1 rounded text-sm font-medium text-primary hover:underline"
              >
                {open ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}
                Debate log ({debate.length}
                {drops.length ? `, ${drops.length} dropped` : ""})
              </button>
              {open && (
                <ul className="mt-2 space-y-1.5" data-testid="debate-log">
                  {debate.map((d, i) => (
                    <li
                      key={i}
                      className={cn(
                        "rounded-md border px-3 py-2 text-sm",
                        d.dropped ? "border-warning-border bg-warning-soft text-amber-900" : "bg-card text-slate-700",
                      )}
                    >
                      {d.agent && <span className="mr-1.5 font-semibold">{titleCase(d.agent)}:</span>}
                      {d.dropped && <span className="mr-1.5 font-semibold">Dropped.</span>}
                      {d.text}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
        <div className="flex shrink-0 gap-2 sm:flex-col">
          <Button asChild size="sm">
            <Link to={validateHref}>
              <FlaskConical /> Validate
            </Link>
          </Button>
          <Button asChild size="sm" variant="outline">
            <Link to={`/history?idea=${encodeURIComponent(idea.idea_id)}`}>History</Link>
          </Button>
        </div>
      </div>
    </Card>
  );
}

const VERDICT_ORDER: Record<string, number> = { GO: 0, PIVOT: 1, INSUFFICIENT_EVIDENCE: 2, "NO-GO": 3 };

export function DiscoverResults({ result }: { result: DiscoverResult }) {
  // Best verdict first (a gate-failed NO-GO can carry a high weighted score), then by score.
  const ideas = React.useMemo(
    () =>
      [...result.ideas].sort(
        (a, b) => (VERDICT_ORDER[a.verdict.verdict] ?? 9) - (VERDICT_ORDER[b.verdict.verdict] ?? 9) || b.verdict.score - a.verdict.score,
      ),
    [result.ideas],
  );
  return (
    <div className="space-y-6" data-testid="discover-results">
      {result.niches?.length > 0 && (
        <section aria-labelledby="niches-h" className="space-y-3">
          <h2 id="niches-h" className="text-base font-semibold">
            Niche trends
          </h2>
          <div className="flex flex-wrap gap-2">
            {result.niches.map((n) => (
              <NicheChip key={n.name} niche={n} />
            ))}
          </div>
        </section>
      )}
      <section aria-labelledby="ideas-h" className="space-y-3">
        <h2 id="ideas-h" className="text-base font-semibold">
          Ranked ideas <span className="font-normal text-muted-foreground">({ideas.length})</span>
        </h2>
        {ideas.length === 0 ? (
          <EmptyState
            icon={Lightbulb}
            title="No ideas survived the debate"
            description="The skeptic dropped every candidate. Try a broader niche wish or scout fresh sources from System & Ops."
          />
        ) : (
          ideas.map((idea, i) => <IdeaResultCard key={idea.idea_id} idea={idea} rank={i + 1} />)
        )}
      </section>
    </div>
  );
}

export default function DiscoverPage() {
  const [params, setParams] = useSearchParams();
  const runId = params.get("run");
  const [wish, setWish] = React.useState("");
  const [finished, setFinished] = React.useState<Run | null>(null);

  const start = useMutation({
    mutationFn: () => api.discover(wish.trim() || undefined),
    onSuccess: (res) => {
      setFinished(null);
      setParams({ run: res.run_id }, { replace: false });
    },
    onError: (err) => toast.error("Could not start discovery", { description: errorMessage(err) }),
  });

  const onFinished = React.useCallback((run: Run) => {
    setFinished(run);
    if (run.status === "completed") toast.success("Discovery finished");
  }, []);

  const result = finished && finished.status === "completed" && isDiscoverResult(finished.result) ? finished.result : null;
  const running = !!runId && !finished;

  return (
    <div>
      <PageHeader
        title="Discover ideas"
        description="Agents analyse niches, scout fresh sources, debate candidate ideas and rank the survivors for your profile."
      />

      <Card className="mb-6 p-5">
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            start.mutate();
          }}
        >
          <Field
            label="Niche wish (optional)"
            htmlFor="niche_wish"
            className="flex-1"
            hint="Leave blank to let Ideon pick promising niches from your interests."
          >
            <Input
              id="niche_wish"
              value={wish}
              onChange={(e) => setWish(e.target.value)}
              placeholder="e.g. tools for student mental health"
              maxLength={200}
            />
          </Field>
          <Button type="submit" size="lg" loading={start.isPending || running} disabled={running}>
            <Sparkles /> {running ? "Discovering..." : "Discover ideas"}
          </Button>
        </form>
      </Card>

      {runId ? (
        <div className="space-y-6">
          <LiveRunPanel key={runId} runId={runId} onFinished={onFinished} />
          {result && <DiscoverResults result={result} />}
          {finished && finished.status === "completed" && !result && (
            <EmptyState title="The run finished without ideas" description="No ranked ideas were returned. Try again with a different niche." />
          )}
        </div>
      ) : (
        <EmptyState
          icon={Lightbulb}
          title="No discovery run yet"
          description="Start one above. You will see every agent step, tool call and the money spent, live."
        />
      )}
    </div>
  );
}
