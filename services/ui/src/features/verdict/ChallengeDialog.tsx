import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, Scale, ShieldAlert } from "lucide-react";
import { errorMessage, type ChallengeResult } from "../../api";
import { Badge } from "../../components/ui/badge";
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
import { titleCase } from "../../lib/format";
import { cn } from "../../lib/utils";

export interface ChallengeTarget {
  dimension: string;
  claim: string;
}

export function ChallengeDialog({
  target,
  onClose,
  onChallenge,
}: {
  target: ChallengeTarget | null;
  onClose: () => void;
  onChallenge: (dimension: string, claim: string) => Promise<ChallengeResult>;
}) {
  const [claim, setClaim] = React.useState("");
  const [outcome, setOutcome] = React.useState<ChallengeResult | null>(null);

  React.useEffect(() => {
    setClaim(target?.claim ?? "");
    setOutcome(null);
  }, [target]);

  const m = useMutation({
    mutationFn: () => onChallenge(target!.dimension, claim.trim()),
    onSuccess: setOutcome,
  });

  const removed = outcome?.outcome === "removed";

  return (
    <Dialog open={!!target} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="challenge-dialog">
        <DialogHeader>
          <div className="mb-1 grid size-10 place-items-center rounded-full bg-primary-soft text-primary">
            <Scale className="size-5" aria-hidden />
          </div>
          <DialogTitle>Challenge this claim</DialogTitle>
          <DialogDescription>
            The critic re-checks the claim against its cited evidence. Unsupported claims are removed and the score is
            penalised in a new version.
          </DialogDescription>
        </DialogHeader>

        {target && (
          <div className="space-y-3">
            <div className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">Dimension</span>
              <Badge variant="default">{titleCase(target.dimension)}</Badge>
            </div>
            <div className="space-y-1.5">
              <label htmlFor="claim-text" className="text-sm font-medium">
                Claim to verify
              </label>
              <Textarea
                id="claim-text"
                value={claim}
                onChange={(e) => setClaim(e.target.value)}
                rows={4}
                disabled={m.isPending || !!outcome}
                maxLength={1000}
              />
            </div>

            {m.isError && (
              <p role="alert" className="text-sm font-medium text-danger">
                {errorMessage(m.error)}
              </p>
            )}

            {outcome && (
              <div
                role="status"
                data-testid="challenge-outcome"
                data-outcome={outcome.outcome}
                className={cn(
                  "space-y-2 rounded-lg border p-4 text-sm",
                  removed ? "border-danger-border bg-danger-soft text-danger" : "border-success-border bg-success-soft text-success",
                )}
              >
                <p className="flex items-center gap-2 font-semibold">
                  {removed ? <ShieldAlert className="size-4" /> : <CheckCircle2 className="size-4" />}
                  {removed ? "Claim removed" : "Claim defended"}
                </p>
                <p className={removed ? "text-red-900" : "text-green-900"}>{outcome.reason}</p>
                {outcome.verified_evidence_ids.length > 0 && (
                  <p className="font-mono text-xs">Verified: {outcome.verified_evidence_ids.join(", ")}</p>
                )}
                <p className="text-xs text-slate-700">
                  {removed
                    ? `A penalty was applied. New version v${outcome.verdict.version} (${outcome.verdict.verdict}, ${outcome.verdict.score.toFixed(1)}).`
                    : `The evidence supports it. Verdict is v${outcome.verdict.version} (${outcome.verdict.verdict}, ${outcome.verdict.score.toFixed(1)}).`}
                </p>
              </div>
            )}
          </div>
        )}

        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            {outcome ? "Close" : "Cancel"}
          </Button>
          {!outcome && (
            <Button onClick={() => m.mutate()} loading={m.isPending} disabled={claim.trim().length < 5}>
              Run challenge
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
