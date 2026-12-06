import * as React from "react";
import { useSearchParams } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { FlaskConical, Lightbulb, RotateCcw, Zap } from "lucide-react";
import { toast } from "sonner";
import { z } from "zod";
import { api, errorMessage, type Run, type ValidateResult } from "../../api";
import { PageHeader } from "../../components/states";
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../../components/ui/card";
import { Field, Input, Textarea } from "../../components/ui/form";
import { LiveRunPanel } from "../runs/LiveRunPanel";
import { VerdictWorkspace } from "../verdict/VerdictWorkspace";

const schema = z.object({
  title: z.string().trim().min(3, "Give your idea a short title (3+ characters).").max(120, "Keep the title under 120 characters."),
  idea_text: z
    .string()
    .trim()
    .min(30, "Describe the idea in at least a couple of sentences (30+ characters).")
    .max(4000, "Keep the description under 4000 characters."),
});
type Values = z.infer<typeof schema>;

const EXAMPLE: Values = {
  title: "Study-group matcher for university courses",
  idea_text:
    "A web app for first-year university students that matches them into small study groups by course, schedule and learning style. Many students struggle to find reliable peers; existing tools are generic chat apps. We would start with one campus and use a short onboarding quiz plus calendar availability to suggest groups.",
};

function isValidateResult(r: Run["result"]): r is ValidateResult {
  return !!r && typeof r === "object" && "verdict" in r && "scores" in r;
}

export default function ValidatePage() {
  const [params, setParams] = useSearchParams();
  const runId = params.get("run");
  const [finished, setFinished] = React.useState<Run | null>(null);
  const [cached, setCached] = React.useState<ValidateResult | null>(null);

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { title: params.get("title") ?? "", idea_text: params.get("text") ?? "" },
    mode: "onTouched",
  });
  const { errors } = form.formState;
  const text = form.watch("idea_text") ?? "";

  const start = useMutation({
    mutationFn: (v: Values) => api.validate(v.title, v.idea_text),
    onSuccess: (res) => {
      setFinished(null);
      if (res.cache_hit && res.result) {
        setCached(res.result);
        const next = new URLSearchParams(params);
        next.delete("run");
        setParams(next, { replace: true });
        toast.success("Served from cache", { description: "This exact idea was validated before. No agents re-ran." });
      } else {
        setCached(null);
        setParams({ run: res.run_id });
      }
    },
    onError: (err) => toast.error("Could not start validation", { description: errorMessage(err) }),
  });

  const onFinished = React.useCallback((run: Run) => {
    setFinished(run);
    if (run.status === "completed") toast.success("Validation complete");
  }, []);

  const result: ValidateResult | null = cached ?? (finished?.status === "completed" && isValidateResult(finished.result) ? finished.result : null);
  const busy = start.isPending || (!!runId && !finished);

  const reset = () => {
    setFinished(null);
    setCached(null);
    setParams({}, { replace: true });
    form.reset({ title: "", idea_text: "" });
  };

  return (
    <div>
      <PageHeader
        title="Validate an idea"
        description="Submit your own idea. Agents gather evidence, score six dimensions and a deterministic engine returns Go / Pivot / No-Go."
        actions={
          (runId || cached) && !busy ? (
            <Button variant="outline" onClick={reset}>
              <RotateCcw /> Validate another
            </Button>
          ) : undefined
        }
      />

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <Card>
          <CardHeader>
            <CardTitle>Your idea</CardTitle>
            <CardDescription>The more concrete you are, the better the evidence match.</CardDescription>
          </CardHeader>
          <CardContent>
            <form
              noValidate
              className="space-y-4"
              onSubmit={form.handleSubmit((v) => {
                setCached(null);
                start.mutate(v);
              })}
            >
              <Field label="Title" htmlFor="title" error={errors.title?.message}>
                <Input
                  id="title"
                  placeholder="e.g. Study-group matcher for university courses"
                  disabled={busy}
                  aria-invalid={!!errors.title}
                  aria-describedby={errors.title ? "title-error" : undefined}
                  {...form.register("title")}
                />
              </Field>
              <Field
                label="Description"
                htmlFor="idea_text"
                error={errors.idea_text?.message}
                hint="Who is it for, what problem does it solve, how does it work, and what makes it different?"
                aside={<span className="font-mono text-xs text-muted-foreground">{text.length}/4000</span>}
              >
                <Textarea
                  id="idea_text"
                  rows={7}
                  placeholder="Describe the idea in a few sentences..."
                  disabled={busy}
                  aria-invalid={!!errors.idea_text}
                  aria-describedby={errors.idea_text ? "idea_text-error" : "idea_text-hint"}
                  {...form.register("idea_text")}
                />
              </Field>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => form.reset(EXAMPLE, { keepDefaultValues: false })}
                >
                  <Lightbulb /> Use an example
                </Button>
                <Button type="submit" size="lg" loading={busy} disabled={busy}>
                  <FlaskConical /> {busy ? "Validating..." : "Validate idea"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>

        <aside className="space-y-3 rounded-xl border bg-card p-5 text-sm shadow-sm lg:sticky lg:top-20">
          <h2 className="font-semibold">What happens next</h2>
          <ol className="list-decimal space-y-1.5 pl-4 text-muted-foreground">
            <li>Agents retrieve evidence and estimate effort.</li>
            <li>Six scorers rate demand, competition, differentiation, feasibility, risk and learning.</li>
            <li>A critic verifies every claim against its sources.</li>
            <li>Hard gates and weights produce a reproducible verdict.</li>
          </ol>
          <p className="text-xs text-muted-foreground">
            We may ask a clarifying question or ask your approval before an expensive search. Identical ideas are served
            from cache.
          </p>
        </aside>
      </div>

      <div className="mt-6 space-y-6">
        {cached && (
          <div
            role="status"
            className="flex items-start gap-3 rounded-xl border border-success-border bg-success-soft p-4 text-sm text-success"
            data-testid="cache-hit-banner"
          >
            <Zap className="mt-0.5 size-4 shrink-0" aria-hidden />
            <div>
              <p className="font-medium">Served from cache</p>
              <p className="text-green-900/90">This idea was already validated, so no agents re-ran and nothing was spent.</p>
            </div>
          </div>
        )}
        {runId && <LiveRunPanel key={runId} runId={runId} onFinished={onFinished} />}
        {result && <VerdictWorkspace initial={result} />}
      </div>
    </div>
  );
}
