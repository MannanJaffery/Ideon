import { ArrowDownRight, ArrowRight, ArrowUpRight } from "lucide-react";
import type { Niche } from "../api";
import { cn } from "../lib/utils";

export function Sparkline({ series, className }: { series?: Niche["monthly_series"]; className?: string }) {
  if (!series || series.length < 2) return null;
  const vals = series.map((p) => p.mentions);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const w = 64;
  const h = 20;
  const pts = vals.map((v, i) => `${((i / (vals.length - 1)) * w).toFixed(1)},${(h - 2 - ((v - min) / span) * (h - 4)).toFixed(1)}`);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className={cn("h-5 w-16 shrink-0", className)} role="img" aria-label={`Mentions per month, ${vals.join(", ")}`}>
      <polyline points={pts.join(" ")} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const TONE: Record<string, { cls: string; label: string; Icon: typeof ArrowUpRight }> = {
  rising: { cls: "border-success-border bg-success-soft text-success", label: "Rising", Icon: ArrowUpRight },
  flat: { cls: "border-border bg-muted text-slate-700", label: "Flat", Icon: ArrowRight },
  saturated: { cls: "border-warning-border bg-warning-soft text-warning", label: "Saturated", Icon: ArrowDownRight },
};

export function NicheChip({ niche, className }: { niche: Niche; className?: string }) {
  const t = TONE[niche.trend_status] ?? TONE.flat;
  return (
    <div
      className={cn("inline-flex items-center gap-2.5 rounded-lg border px-3 py-2 text-sm", t.cls, className)}
      data-testid="niche-chip"
      title={`Trend slope ${niche.trend_slope?.toFixed?.(2) ?? niche.trend_slope}`}
    >
      <t.Icon className="size-4 shrink-0" aria-hidden />
      <div className="min-w-0">
        <p className="truncate font-medium leading-tight">{niche.name}</p>
        <p className="text-[11px] leading-tight opacity-90">
          {t.label} - {niche.size} cards
        </p>
      </div>
      <Sparkline series={niche.monthly_series} />
    </div>
  );
}
