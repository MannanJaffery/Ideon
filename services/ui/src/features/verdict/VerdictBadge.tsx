import { CheckCircle2, CircleHelp, Shuffle, XCircle } from "lucide-react";
import type { VerdictLabel } from "../../api";
import { Badge } from "../../components/ui/badge";
import { cn } from "../../lib/utils";

const META: Record<VerdictLabel, { variant: "success" | "warning" | "danger" | "neutral"; label: string; Icon: typeof CheckCircle2 }> = {
  GO: { variant: "success", label: "GO", Icon: CheckCircle2 },
  PIVOT: { variant: "warning", label: "PIVOT", Icon: Shuffle },
  "NO-GO": { variant: "danger", label: "NO-GO", Icon: XCircle },
  INSUFFICIENT_EVIDENCE: { variant: "neutral", label: "Insufficient evidence", Icon: CircleHelp },
};

export function verdictTone(v: VerdictLabel) {
  return META[v]?.variant ?? "neutral";
}

export function VerdictBadge({ verdict, size = "md", className, testId = "verdict-badge" }: { verdict: VerdictLabel; size?: "md" | "lg"; className?: string; testId?: string }) {
  const m = META[verdict] ?? META.INSUFFICIENT_EVIDENCE;
  return (
    <Badge
      variant={m.variant}
      className={cn(size === "lg" && "px-3.5 py-1 text-sm [&_svg]:size-4", className)}
      data-testid={testId}
    >
      <m.Icon aria-hidden />
      {m.label}
    </Badge>
  );
}
