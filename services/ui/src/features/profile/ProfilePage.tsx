import * as React from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Clock, Rocket, Save, Sparkles, GraduationCap, Briefcase } from "lucide-react";
import { toast } from "sonner";
import { z } from "zod";
import { api, errorMessage, type Goal, type StudentProfile } from "../../api";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../../components/ui/card";
import { Field, Input, Select } from "../../components/ui/form";
import { Skeleton } from "../../components/ui/misc";
import { TagInput } from "../../components/ui/tag-input";
import { ErrorState, PageHeader } from "../../components/states";
import { titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";
import { isDefaultProfile, profileKey, totalAvailableHours, useGoalWeights, useProfile, weightsKey } from "./queries";

const num = (label: string) => z.number({ error: `${label} must be a number.` });

const schema = z.object({
  skills: z.array(z.string()).min(1, "Add at least one skill so feasibility can be judged."),
  interests: z.array(z.string()),
  hours_per_week: num("Hours per week").gt(0, "Must be more than 0.").max(168, "A week only has 168 hours."),
  weeks_available: num("Weeks").int("Use whole weeks.").min(1, "At least 1 week.").max(104, "Up to 104 weeks."),
  team_size: num("Team size").int("Use whole people.").min(1, "At least 1 person.").max(20, "Up to 20 people."),
  compute: z.enum(["laptop", "free_gpu", "paid"]),
  goal: z.enum(["startup", "portfolio", "course_project"]),
});
type Values = z.infer<typeof schema>;

const GOALS: Array<{ value: Goal; label: string; text: string; icon: React.ComponentType<{ className?: string }> }> = [
  { value: "startup", label: "Startup", text: "Weights demand and differentiation higher.", icon: Rocket },
  { value: "portfolio", label: "Portfolio", text: "Balances learning, feasibility and polish.", icon: Briefcase },
  { value: "course_project", label: "Course project", text: "Favors feasibility and learning value.", icon: GraduationCap },
];

const COMPUTE: Array<{ value: Values["compute"]; label: string }> = [
  { value: "laptop", label: "Laptop only" },
  { value: "free_gpu", label: "Free GPU (Colab/Kaggle)" },
  { value: "paid", label: "Paid cloud compute" },
];

const SKILL_SUGGESTIONS = ["Python", "React", "SQL", "Machine learning", "Data analysis", "Mobile", "Design"];
const INTEREST_SUGGESTIONS = ["Education", "Health", "Fintech", "Sustainability", "Developer tools", "Productivity"];

function WeightsCard({ savedGoal, dirtyGoal }: { savedGoal?: Goal; dirtyGoal?: Goal }) {
  const { data, isLoading, isError, error, refetch } = useGoalWeights();
  const entries = Object.entries(data?.weights ?? {});
  const sum = entries.reduce((a, [, v]) => a + v, 0) || 1;
  const asPct = (v: number) => (sum > 1.5 ? (v / sum) * 100 : v * 100);
  const max = Math.max(1, ...entries.map(([, v]) => asPct(v)));
  return (
    <Card>
      <CardHeader>
        <CardTitle>Scoring weights for your goal</CardTitle>
        <CardDescription>
          How much each dimension counts toward your weighted score for a{" "}
          <strong className="font-medium text-foreground">{titleCase(data?.goal ?? savedGoal ?? "portfolio")}</strong> goal.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {isLoading && Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-5 w-full" />)}
        {isError && <ErrorState error={error} onRetry={() => refetch()} compact title="Could not load weights" />}
        {!isLoading && !isError && entries.length === 0 && (
          <p className="text-sm text-muted-foreground">No weight preset reported by the server yet.</p>
        )}
        <ul className="space-y-2.5">
          {entries.map(([dim, v]) => (
            <li key={dim} className="space-y-1">
              <div className="flex justify-between text-xs">
                <span className="font-medium">{titleCase(dim)}</span>
                <span className="font-mono text-muted-foreground">{asPct(v).toFixed(0)}%</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-slate-200">
                <div className="h-full rounded-full bg-primary" style={{ width: `${(asPct(v) / max) * 100}%` }} />
              </div>
            </li>
          ))}
        </ul>
        {dirtyGoal && savedGoal && dirtyGoal !== savedGoal && (
          <p role="status" className="rounded-md bg-warning-soft p-2 text-xs text-warning">
            You selected {titleCase(dirtyGoal)}. Save to see its weight preset here.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export default function ProfilePage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const { data: profile, isLoading, isError, error, refetch } = useProfile();
  const onboarding = (location.state as { onboarding?: boolean } | null)?.onboarding || isDefaultProfile(profile);

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    values: profile
      ? {
          skills: profile.skills,
          interests: profile.interests,
          hours_per_week: profile.hours_per_week,
          weeks_available: profile.weeks_available,
          team_size: profile.team_size,
          compute: profile.compute,
          goal: profile.goal,
        }
      : undefined,
    resetOptions: { keepDirtyValues: true },
  });
  const { errors, isDirty } = form.formState;
  const watched = form.watch();
  const total = totalAvailableHours(watched);

  const save = useMutation({
    mutationFn: (v: Values) => api.updateProfile({ ...(profile as StudentProfile), ...v }),
    onSuccess: (saved, v) => {
      qc.setQueryData(profileKey, saved);
      qc.invalidateQueries({ queryKey: weightsKey });
      form.reset({ ...v });
      toast.success(`Profile saved${saved.profile_version ? ` (version ${saved.profile_version})` : ""}`, {
        description: "New validations will use these details.",
      });
      if (onboarding) navigate("/discover", { replace: true });
    },
    onError: (err) => toast.error("Could not save your profile", { description: errorMessage(err) }),
  });

  if (isLoading) {
    return (
      <div className="space-y-4" aria-busy>
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-72 w-full" />
      </div>
    );
  }
  if (isError) return <ErrorState error={error} onRetry={() => refetch()} title="Could not load your profile" />;

  return (
    <div>
      <PageHeader
        title="Your profile"
        description="Skills, time and goal personalise feasibility checks and how the six dimensions are weighted."
        actions={profile?.profile_version ? <Badge variant="neutral">Profile v{profile.profile_version}</Badge> : undefined}
      />

      {onboarding && (
        <div
          role="status"
          className="mb-6 flex items-start gap-3 rounded-xl border border-primary/20 bg-primary-soft p-4 text-sm text-primary-soft-foreground"
        >
          <Sparkles className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">Welcome to Ideon. Let&apos;s set up your profile first.</p>
            <p className="text-indigo-900/80">It takes a minute and makes every verdict fit your real constraints.</p>
          </div>
        </div>
      )}

      <form
        noValidate
        onSubmit={form.handleSubmit((v) => save.mutate(v))}
        className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]"
      >
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Skills &amp; interests</CardTitle>
              <CardDescription>Press Enter or comma to add. Be specific: &quot;React&quot; beats &quot;web&quot;.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <Field label="Skills" htmlFor="skills" error={errors.skills?.message}>
                <Controller
                  control={form.control}
                  name="skills"
                  render={({ field }) => (
                    <TagInput
                      id="skills"
                      value={field.value ?? []}
                      onChange={(v) => field.onChange(v)}
                      placeholder="e.g. Python, React, SQL"
                      suggestions={SKILL_SUGGESTIONS}
                      aria-invalid={!!errors.skills}
                      aria-describedby={errors.skills ? "skills-error" : undefined}
                    />
                  )}
                />
              </Field>
              <Field label="Interests" htmlFor="interests" hint="Used to steer Discover toward domains you care about.">
                <Controller
                  control={form.control}
                  name="interests"
                  render={({ field }) => (
                    <TagInput
                      id="interests"
                      value={field.value ?? []}
                      onChange={(v) => field.onChange(v)}
                      placeholder="e.g. education, health"
                      suggestions={INTEREST_SUGGESTIONS}
                    />
                  )}
                />
              </Field>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Time &amp; team</CardTitle>
              <CardDescription>Used for the feasibility gate (estimated hours vs. what you can invest).</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-3">
              <Field label="Hours per week" htmlFor="hours_per_week" error={errors.hours_per_week?.message}>
                <Input
                  id="hours_per_week"
                  type="number"
                  inputMode="decimal"
                  step="0.5"
                  min={0}
                  aria-invalid={!!errors.hours_per_week}
                  {...form.register("hours_per_week", { valueAsNumber: true })}
                />
              </Field>
              <Field label="Weeks available" htmlFor="weeks_available" error={errors.weeks_available?.message}>
                <Input
                  id="weeks_available"
                  type="number"
                  inputMode="numeric"
                  min={1}
                  aria-invalid={!!errors.weeks_available}
                  {...form.register("weeks_available", { valueAsNumber: true })}
                />
              </Field>
              <Field label="Team size" htmlFor="team_size" error={errors.team_size?.message}>
                <Input
                  id="team_size"
                  type="number"
                  inputMode="numeric"
                  min={1}
                  aria-invalid={!!errors.team_size}
                  {...form.register("team_size", { valueAsNumber: true })}
                />
              </Field>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Compute &amp; goal</CardTitle>
            </CardHeader>
            <CardContent className="space-y-5">
              <Field label="Compute available" htmlFor="compute">
                <Select id="compute" {...form.register("compute")}>
                  {COMPUTE.map((c) => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <fieldset className="space-y-1.5">
                <legend className="mb-1.5 text-sm font-medium">What is this project for?</legend>
                <div className="grid gap-3 sm:grid-cols-3">
                  {GOALS.map(({ value, label, text, icon: Icon }) => {
                    const selected = watched.goal === value;
                    return (
                      <label
                        key={value}
                        className={cn(
                          "flex cursor-pointer flex-col gap-1.5 rounded-lg border bg-card p-3 text-sm transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
                          selected ? "border-primary bg-primary-soft ring-1 ring-primary" : "hover:bg-muted",
                        )}
                      >
                        <input type="radio" value={value} className="sr-only" {...form.register("goal")} />
                        <span className="flex items-center gap-2 font-medium">
                          <Icon className={cn("size-4", selected ? "text-primary" : "text-muted-foreground")} />
                          {label}
                        </span>
                        <span className="text-xs text-muted-foreground">{text}</span>
                      </label>
                    );
                  })}
                </div>
              </fieldset>
            </CardContent>
          </Card>

          <div className="flex items-center justify-end gap-3">
            {isDirty && <span className="text-xs text-muted-foreground">You have unsaved changes</span>}
            <Button type="submit" size="lg" loading={save.isPending} disabled={!isDirty && !onboarding}>
              <Save /> {onboarding ? "Save and continue" : "Save profile"}
            </Button>
          </div>
        </div>

        <aside className="space-y-6 lg:sticky lg:top-20">
          <Card>
            <CardContent className="flex items-center gap-4 p-5">
              <span className="grid size-11 shrink-0 place-items-center rounded-lg bg-primary-soft text-primary">
                <Clock className="size-5" />
              </span>
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Total available hours</p>
                <p className="font-mono text-3xl font-semibold tabular-nums" data-testid="total-hours">
                  {total.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                </p>
                <p className="text-xs text-muted-foreground">
                  {watched.hours_per_week || 0}h x {watched.weeks_available || 0} weeks x {watched.team_size || 0}{" "}
                  {Number(watched.team_size) === 1 ? "person" : "people"}
                </p>
              </div>
            </CardContent>
          </Card>
          <WeightsCard savedGoal={profile?.goal} dirtyGoal={watched.goal} />
        </aside>
      </form>
    </div>
  );
}
