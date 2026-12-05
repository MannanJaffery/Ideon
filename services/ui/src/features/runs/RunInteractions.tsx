import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import { CircleHelp, ShieldQuestion, ThumbsDown, ThumbsUp } from "lucide-react";
import { toast } from "sonner";
import { api, errorMessage, type ClarifyingQuestion, type PendingApproval, type Run } from "../../api";
import { Button } from "../../components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "../../components/ui/dialog";
import { Textarea } from "../../components/ui/form";
import { fmtUsd } from "../../lib/format";
import { cn } from "../../lib/utils";

export function ClarifyDialog({
  runId,
  question,
  open,
  onOpenChange,
  onAnswered,
}: {
  runId: string;
  question: ClarifyingQuestion;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onAnswered: () => void;
}) {
  const [choice, setChoice] = React.useState<string>("");
  const [text, setText] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);

  // A new question resets the dialog.
  React.useEffect(() => {
    setChoice("");
    setText("");
    setError(null);
  }, [question.question_id]);

  const answer = (text.trim() || choice).trim();
  const m = useMutation({
    mutationFn: () => api.answerRun(runId, answer),
    onSuccess: () => {
      toast.success("Answer sent. The agents are continuing.");
      onOpenChange(false);
      onAnswered();
    },
    onError: (err) => {
      setError(errorMessage(err));
      onAnswered(); // the run may have moved on; re-read its state
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent aria-describedby="clarify-desc" data-testid="clarify-dialog">
        <DialogHeader>
          <div className="mb-1 grid size-10 place-items-center rounded-full bg-warning-soft text-warning">
            <CircleHelp className="size-5" aria-hidden />
          </div>
          <DialogTitle>One quick question first</DialogTitle>
          <DialogDescription id="clarify-desc">
            The agents need a detail to score your idea accurately instead of guessing.
          </DialogDescription>
        </DialogHeader>

        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (answer) {
              setError(null);
              m.mutate();
            }
          }}
        >
          <div className="space-y-1.5">
            <p className="text-sm font-medium" id="clarify-q">
              {question.question}
            </p>
            {question.why && <p className="text-xs text-muted-foreground">Why we ask: {question.why}</p>}
          </div>

          {question.options && question.options.length > 0 && (
            <div role="radiogroup" aria-labelledby="clarify-q" className="grid gap-2">
              {question.options.map((opt) => (
                <label
                  key={opt}
                  className={cn(
                    "flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
                    choice === opt && !text.trim() ? "border-primary bg-primary-soft" : "hover:bg-muted",
                  )}
                >
                  <input
                    type="radio"
                    name="clarify-option"
                    value={opt}
                    checked={choice === opt}
                    onChange={() => {
                      setChoice(opt);
                      setText("");
                    }}
                    className="size-4 accent-indigo-600"
                  />
                  {opt}
                </label>
              ))}
            </div>
          )}

          <div className="space-y-1.5">
            <label htmlFor="clarify-answer" className="text-sm font-medium">
              {question.options?.length ? "Or answer in your own words" : "Your answer"}
            </label>
            <Textarea
              id="clarify-answer"
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                if (e.target.value) setChoice("");
              }}
              rows={3}
              placeholder="Type your answer"
              maxLength={1000}
            />
          </div>

          {error && (
            <p role="alert" className="text-sm font-medium text-danger">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Answer later
            </Button>
            <Button type="submit" disabled={!answer} loading={m.isPending}>
              Send answer
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function ApprovalDialog({
  runId,
  approval,
  spent,
  budget,
  open,
  onOpenChange,
  onDecided,
}: {
  runId: string;
  approval: PendingApproval;
  spent: number;
  budget: number;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onDecided: () => void;
}) {
  const [error, setError] = React.useState<string | null>(null);
  const m = useMutation({
    mutationFn: (approved: boolean) => api.approveRun(runId, approved),
    onSuccess: (_r, approved) => {
      toast[approved ? "success" : "info"](approved ? "Approved. Running the deeper search." : "Declined. The run will stop.");
      onOpenChange(false);
      onDecided();
    },
    onError: (err) => {
      setError(errorMessage(err));
      onDecided();
    },
  });
  const projected = spent + approval.estimated_cost_usd;
  const over = budget > 0 && projected > budget;

  return (
    <Dialog open={open} onOpenChange={() => undefined}>
      <DialogContent
        hideClose
        aria-describedby="approval-desc"
        onEscapeKeyDown={(e) => e.preventDefault()}
        onInteractOutside={(e) => e.preventDefault()}
        data-testid="approval-dialog"
      >
        <DialogHeader>
          <div className="mb-1 grid size-10 place-items-center rounded-full bg-warning-soft text-warning">
            <ShieldQuestion className="size-5" aria-hidden />
          </div>
          <DialogTitle>Approve an expensive step?</DialogTitle>
          <DialogDescription id="approval-desc">
            Ideon asks before spending beyond the normal budget. Nothing runs until you decide.
          </DialogDescription>
        </DialogHeader>

        <dl className="space-y-3 rounded-lg border bg-muted/60 p-4 text-sm">
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">Action</dt>
            <dd className="text-right font-medium">{approval.action}</dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">Estimated cost</dt>
            <dd className="font-mono font-semibold" data-testid="approval-cost">
              {fmtUsd(approval.estimated_cost_usd)}
            </dd>
          </div>
          {budget > 0 && (
            <div className="flex justify-between gap-4">
              <dt className="text-muted-foreground">Spend after approval</dt>
              <dd className={cn("font-mono", over ? "font-semibold text-warning" : "")}>
                {fmtUsd(projected)} / {fmtUsd(budget, 2)}
              </dd>
            </div>
          )}
          <div>
            <dt className="text-muted-foreground">Why it is needed</dt>
            <dd className="mt-0.5">{approval.reason}</dd>
          </div>
        </dl>

        {error && (
          <p role="alert" className="text-sm font-medium text-danger">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => m.mutate(false)} disabled={m.isPending}>
            <ThumbsDown /> Decline
          </Button>
          <Button variant="success" onClick={() => m.mutate(true)} loading={m.isPending}>
            <ThumbsUp /> Approve
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Renders the dialogs (and a re-open banner) for whatever a run is currently waiting on. */
export function RunInteractions({ run, onChanged }: { run: Run; onChanged: () => void }) {
  const clarifyId = run.status === "waiting_clarification" ? run.clarifying_question?.question_id : undefined;
  const [clarifyOpen, setClarifyOpen] = React.useState(true);
  const [seenQuestion, setSeenQuestion] = React.useState<string | undefined>();

  // Open automatically whenever a new question arrives.
  React.useEffect(() => {
    if (clarifyId && clarifyId !== seenQuestion) {
      setSeenQuestion(clarifyId);
      setClarifyOpen(true);
    }
  }, [clarifyId, seenQuestion]);

  if (run.status === "waiting_clarification" && run.clarifying_question) {
    return (
      <>
        {!clarifyOpen && (
          <div role="status" className="flex flex-wrap items-center gap-3 border-b bg-warning-soft p-4 text-sm text-warning">
            <CircleHelp className="size-4 shrink-0" aria-hidden />
            <span className="flex-1 font-medium">The agents are waiting for your answer.</span>
            <Button size="sm" onClick={() => setClarifyOpen(true)}>
              Answer question
            </Button>
          </div>
        )}
        <ClarifyDialog
          runId={run.run_id}
          question={run.clarifying_question}
          open={clarifyOpen}
          onOpenChange={setClarifyOpen}
          onAnswered={onChanged}
        />
      </>
    );
  }

  if (run.status === "waiting_approval" && run.pending_approval) {
    return (
      <ApprovalDialog
        runId={run.run_id}
        approval={run.pending_approval}
        spent={run.cost_usd}
        budget={run.budget_usd}
        open
        onOpenChange={() => undefined}
        onDecided={onChanged}
      />
    );
  }
  return null;
}
