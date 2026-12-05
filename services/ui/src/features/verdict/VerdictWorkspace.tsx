import { Card } from "../../components/ui/card";
import type { ValidateResult } from "../../api";
import { fmtPct } from "../../lib/format";
import { VerdictBadge } from "./VerdictBadge";

/** Placeholder summary; replaced by the full verdict card in the next step. */
export function VerdictWorkspace({ initial }: { initial: ValidateResult }) {
  return (
    <Card className="space-y-2 p-5" data-testid="verdict-summary">
      <div className="flex items-center gap-3">
        <VerdictBadge verdict={initial.verdict} size="lg" />
        <span className="font-mono text-sm">
          {initial.score.toFixed(1)}/100 - confidence {fmtPct(initial.confidence)}
        </span>
      </div>
      {initial.reason && <p className="text-sm text-slate-700">{initial.reason}</p>}
    </Card>
  );
}
