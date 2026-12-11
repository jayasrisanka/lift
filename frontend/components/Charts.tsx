// Dependency-free SVG charts: a forest plot for effects with confidence intervals, and a line chart
// with optional bands and reference lines.

import { useId, type ReactNode } from "react";

export type ForestRow = {
  label: ReactNode;
  sub?: ReactNode;
  est: number;
  lo: number;
  hi: number;
  tone?: "good" | "bad" | "neutral" | "muted";
  right?: ReactNode;
};

export function Forest({ rows, format = (v) => `${(v * 100).toFixed(0)}%` }: { rows: ForestRow[]; format?: (v: number) => string }) {
  const W = 420;
  const lo = Math.min(-0.02, ...rows.map((r) => r.lo));
  const hi = Math.max(0.02, ...rows.map((r) => r.hi));
  const pad = (hi - lo) * 0.08;
  const x0 = lo - pad;
  const x1 = hi + pad;
  const sx = (v: number) => ((v - x0) / (x1 - x0)) * W;
  return (
    <div className="forest">
      {rows.map((r, i) => (
        <div key={i} className="forest-row">
          <div className="forest-label">
            {r.label}
            {r.sub && <div className="muted tiny">{r.sub}</div>}
          </div>
          <svg viewBox={`0 0 ${W} 28`} className="forest-svg" preserveAspectRatio="none">
            <line x1={sx(0)} x2={sx(0)} y1={0} y2={28} className="zero" />
            <line x1={sx(r.lo)} x2={sx(r.hi)} y1={14} y2={14} className={`ci ${r.tone ?? "neutral"}`} />
            <line x1={sx(r.lo)} x2={sx(r.lo)} y1={9} y2={19} className={`ci ${r.tone ?? "neutral"}`} />
            <line x1={sx(r.hi)} x2={sx(r.hi)} y1={9} y2={19} className={`ci ${r.tone ?? "neutral"}`} />
            <circle cx={sx(r.est)} cy={14} r={5} className={`dot ${r.tone ?? "neutral"}`} />
          </svg>
          <div className="forest-right">{r.right}</div>
        </div>
      ))}
      <div className="forest-row axis-row">
        <div />
        <div className="forest-axis">
          <span>{format(x0)}</span>
          <span>0</span>
          <span>{format(x1)}</span>
        </div>
        <div />
      </div>
    </div>
  );
}

type Series = { points: { x: number; y: number }[]; className: string; band?: { lo: number; hi: number }[] };

export function LineChart({
  series,
  xLabel,
  yLabel,
  refLines = [],
  yFormat = (v) => v.toFixed(2),
  xFormat = (v) => String(Math.round(v)),
  yDomain,
  height = 240,
  log = false,
}: {
  series: Series[];
  xLabel: string;
  yLabel: string;
  refLines?: { y: number; label: string; className?: string; labelAt?: "start" | "end" }[];
  yFormat?: (v: number) => string;
  xFormat?: (v: number) => string;
  yDomain?: [number, number];
  height?: number;
  log?: boolean;
}) {
  const clipId = useId().replace(/:/g, "");
  const W = 560;
  const H = height;
  const P = { l: 64, r: 16, t: 14, b: 38 };
  const xs = series.flatMap((s) => s.points.map((p) => p.x));
  const ys = series.flatMap((s) => [...s.points.map((p) => p.y), ...(s.band ?? []).flatMap((b) => [b.lo, b.hi])]);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const tf = (v: number) => (log ? Math.log10(Math.max(v, 1e-6)) : v);
  const [y0, y1] = yDomain ?? [Math.min(...ys, ...refLines.map((r) => r.y)), Math.max(...ys, ...refLines.map((r) => r.y))];
  const sx = (x: number) => P.l + ((x - x0) / (x1 - x0 || 1)) * (W - P.l - P.r);
  const sy = (y: number) => H - P.b - ((tf(y) - tf(y0)) / (tf(y1) - tf(y0) || 1)) * (H - P.t - P.b);
  const path = (pts: { x: number; y: number }[]) => pts.map((p, i) => `${i ? "L" : "M"}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(" ");
  const ticks = log ? [y0, Math.sqrt(y0 * y1), y1] : [0, 0.25, 0.5, 0.75, 1].map((t) => y0 + (y1 - y0) * t);
  const xticks = [0, 0.25, 0.5, 0.75, 1].map((t) => x0 + (x1 - x0) * t);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${yLabel} by ${xLabel}`}>
      <defs>
        <clipPath id={clipId}>
          <rect x={P.l} y={P.t} width={W - P.l - P.r} height={H - P.t - P.b} />
        </clipPath>
      </defs>
      {ticks.map((v, i) => (
        <g key={i}>
          <line x1={P.l} x2={W - P.r} y1={sy(v)} y2={sy(v)} className="grid" />
          <text x={P.l - 6} y={sy(v) + 4} className="axis" textAnchor="end">
            {yFormat(v)}
          </text>
        </g>
      ))}
      {xticks.map((v, i) => (
        <text key={i} x={sx(v)} y={H - P.b + 16} className="axis" textAnchor="middle">
          {xFormat(v)}
        </text>
      ))}
      {series.map(
        (s, i) =>
          s.band && (
            <path
              key={`b${i}`}
              clipPath={`url(#${clipId})`}
              className={`band ${s.className}`}
              d={`${path(s.points.map((p, j) => ({ x: p.x, y: s.band![j].hi })))} L${s.points
                .slice()
                .reverse()
                .map((p, j) => `${sx(p.x).toFixed(1)},${sy(s.band![s.points.length - 1 - j].lo).toFixed(1)}`)
                .join(" L")} Z`}
            />
          ),
      )}
      {refLines.map((r, i) => (
        <g key={i}>
          <line x1={P.l} x2={W - P.r} y1={sy(r.y)} y2={sy(r.y)} className={`ref ${r.className ?? ""}`} />
          <text
            x={r.labelAt === "start" ? P.l + 6 : W - P.r - 4}
            y={sy(r.y) - 5}
            className="ref-label"
            textAnchor={r.labelAt === "start" ? "start" : "end"}
          >
            {r.label}
          </text>
        </g>
      ))}
      {series.map((s, i) => (
        <path key={i} d={path(s.points)} className={`line ${s.className}`} clipPath={`url(#${clipId})`} />
      ))}
      <text x={(P.l + W - P.r) / 2} y={H - 4} className="axis-title" textAnchor="middle">
        {xLabel}
      </text>
      <text x={12} y={(P.t + H - P.b) / 2} className="axis-title" textAnchor="middle" transform={`rotate(-90 12 ${(P.t + H - P.b) / 2})`}>
        {yLabel}
      </text>
    </svg>
  );
}
