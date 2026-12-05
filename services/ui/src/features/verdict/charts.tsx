import { Legend, PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar, RadarChart, ResponsiveContainer, Tooltip } from "recharts";
import { titleCase } from "../../lib/format";

export interface RadarSeries {
  name: string;
  color: string;
  values: Record<string, number>;
}

export const CHART_COLORS = { primary: "#4f46e5", secondary: "#0d9488" };

/** Radar of 0-5 dimension scores; pass two series to overlay (compare). */
export function ScoreRadar({ series, height = 260, dimensions }: { series: RadarSeries[]; height?: number; dimensions?: string[] }) {
  const dims = dimensions ?? Array.from(new Set(series.flatMap((s) => Object.keys(s.values))));
  const data = dims.map((d) => {
    const row: Record<string, string | number> = { dimension: titleCase(d) };
    for (const s of series) row[s.name] = s.values[d] ?? 0;
    return row;
  });
  const summary = series
    .map((s) => `${s.name}: ${dims.map((d) => `${titleCase(d)} ${(s.values[d] ?? 0).toFixed(1)}`).join(", ")}`)
    .join(". ");
  return (
    <div role="img" aria-label={`Radar chart of dimension scores out of 5. ${summary}`} style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <RadarChart data={data} outerRadius="62%">
          <PolarGrid stroke="#cbd5e1" />
          <PolarAngleAxis dataKey="dimension" tick={{ fill: "#334155", fontSize: 11 }} />
          <PolarRadiusAxis domain={[0, 5]} tickCount={6} tick={{ fill: "#64748b", fontSize: 9 }} axisLine={false} angle={90} />
          {series.map((s) => (
            <Radar key={s.name} name={s.name} dataKey={s.name} stroke={s.color} fill={s.color} fillOpacity={series.length > 1 ? 0.18 : 0.25} strokeWidth={2} isAnimationActive={false} />
          ))}
          <Tooltip
            formatter={(v) => (typeof v === "number" ? v.toFixed(1) : String(v))}
            contentStyle={{ borderRadius: 8, borderColor: "#e2e8f0", fontSize: 12 }}
          />
          {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
        </RadarChart>
      </ResponsiveContainer>
    </div>
  );
}
