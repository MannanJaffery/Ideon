export const fmtUsd = (n?: number | null, digits = 4) =>
  n == null || Number.isNaN(n) ? "-" : `$${n.toFixed(digits)}`;

export const fmtMs = (n?: number | null) => {
  if (n == null) return "-";
  return n >= 1000 ? `${(n / 1000).toFixed(1)}s` : `${Math.round(n)}ms`;
};

export const fmtPct = (n?: number | null, digits = 0) => (n == null ? "-" : `${(n * 100).toFixed(digits)}%`);

export const fmtNum = (n?: number | null) => (n == null ? "-" : n.toLocaleString());

export const humanize = (s: string) => s.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();

export const titleCase = (s: string) => humanize(s).replace(/\b\w/g, (c) => c.toUpperCase());

export function fmtDate(iso?: string | null) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function timeAgo(iso?: string | null, now = Date.now()) {
  if (!iso) return "never";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return iso;
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}
