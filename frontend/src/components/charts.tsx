/** Dependency-free SVG charts. Missing days are gaps — never drawn as zero. */
import { useId } from "react";

export interface Point {
  label: string;
  value: number | null;
}

export function BarChart({ points, height = 140, unit = "", color = "var(--c-primary)", ariaLabel }: { points: Point[]; height?: number; unit?: string; color?: string; ariaLabel: string }) {
  const values = points.map((p) => p.value).filter((v): v is number => v !== null);
  if (!values.length) return null;
  const max = Math.max(...values, 1);
  const w = 600;
  const gap = 2;
  const bw = Math.max(2, w / points.length - gap);
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${w} ${height + 20}`} role="img" aria-label={ariaLabel} preserveAspectRatio="none">
        {points.map((p, i) => {
          if (p.value === null) return null;
          const h = (p.value / max) * height;
          return (
            <rect key={i} x={i * (bw + gap)} y={height - h} width={bw} height={Math.max(h, 1)} rx={2} fill={color}>
              <title>{`${p.label}: ${p.value}${unit}`}</title>
            </rect>
          );
        })}
        <line x1="0" x2={w} y1={height} y2={height} stroke="var(--c-border)" />
        <text x="0" y={height + 16} className="chart-axis">
          {points[0]?.label}
        </text>
        <text x={w} y={height + 16} textAnchor="end" className="chart-axis">
          {points[points.length - 1]?.label}
        </text>
      </svg>
      <figcaption className="sr-only">{ariaLabel}</figcaption>
    </figure>
  );
}

/** `connectGaps` joins sparse samples (e.g. weekly weights); otherwise missing days break the line. */
export function LineChart({ series, height = 160, ariaLabel, valueLabels = false }: { series: { name: string; points: Point[]; color: string; dashed?: boolean; connectGaps?: boolean }[]; height?: number; ariaLabel: string; valueLabels?: boolean }) {
  const id = useId();
  const all = series.flatMap((s) => s.points.map((p) => p.value)).filter((v): v is number => v !== null);
  if (!all.length) return null;
  const max = Math.max(...all);
  const min = Math.min(0, ...all);
  const w = 600;
  const len = Math.max(...series.map((s) => s.points.length));
  const x = (i: number) => (len <= 1 ? w / 2 : (i / (len - 1)) * w);
  const y = (v: number) => height - ((v - min) / (max - min || 1)) * height;
  return (
    <figure className="chart">
      {valueLabels && (
        <div className="chart-scale" aria-hidden="true">
          <span>▲ {fmtAxis(max)}</span>
          {min < 0 && <span>▼ {fmtAxis(min)} · - - - 0</span>}
        </div>
      )}
      <svg viewBox={`-4 -4 ${w + 8} ${height + 28}`} role="img" aria-label={ariaLabel} preserveAspectRatio="none">
        <line x1="0" x2={w} y1={height} y2={height} stroke="var(--c-border)" />
        {valueLabels && min < 0 && <line x1="0" x2={w} y1={y(0)} y2={y(0)} stroke="var(--c-border)" strokeDasharray="4 4" />}
        {series.map((s, si) => {
          // break the line at gaps (null values)
          const segs: string[] = [];
          let cur = "";
          s.points.forEach((p, i) => {
            if (p.value === null) {
              if (s.connectGaps) return;
              if (cur) segs.push(cur);
              cur = "";
            } else cur += `${cur ? "L" : "M"}${x(i)},${y(p.value)} `;
          });
          if (cur) segs.push(cur);
          return (
            <g key={`${id}-${si}`}>
              {segs.map((d, k) => (
                <path key={k} d={d} fill="none" stroke={s.color} strokeWidth={2.5} strokeDasharray={s.dashed ? "6 5" : undefined} vectorEffect="non-scaling-stroke" />
              ))}
              {s.points.map((p, i) =>
                p.value === null ? null : (
                  <circle key={i} cx={x(i)} cy={y(p.value)} r={3} fill={s.color}>
                    <title>{`${s.name} · ${p.label}: ${p.value}`}</title>
                  </circle>
                ),
              )}
            </g>
          );
        })}
        <text x="0" y={height + 18} className="chart-axis">
          {series[0]?.points[0]?.label}
        </text>
        <text x={w} y={height + 18} textAnchor="end" className="chart-axis">
          {series[0]?.points[series[0].points.length - 1]?.label}
        </text>
      </svg>
      {series.length > 1 && (
        <figcaption className="chart-legend">
          {series.map((s) => (
            <span key={s.name}>
              <i style={{ background: s.color }} /> {s.name}
            </span>
          ))}
        </figcaption>
      )}
    </figure>
  );
}

function fmtAxis(v: number) {
  const a = Math.abs(v);
  const t = a >= 1e7 ? `${(v / 1e7).toFixed(1)} Cr` : a >= 1e5 ? `${(v / 1e5).toFixed(1)} L` : a >= 1e3 ? `${(v / 1e3).toFixed(1)}k` : a >= 10 ? v.toFixed(0) : v.toFixed(2);
  return t;
}
