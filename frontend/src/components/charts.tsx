/**
 * Charts, hand-built as SVG.
 *
 * No charting library. Three reasons, in order of weight: the bundle must run
 * with no network because judges run it against a local dataset; the shapes
 * here are specific enough that a general library would be fought rather than
 * used (regime shading behind a rolling line, a boundary-probability curve
 * aligned to the same x-axis, a Wilson interval drawn against a league marker);
 * and SVG rendered by React means a screenshot is deterministic.
 */

import type { ArcMetric, MetricDefinition, Segment, SeriesPoint } from "../lib/api";
import { formatValue, percent, roleColor } from "../lib/format";

const SIGNAL = "#32d3e8";
const MUTED = "#3f4a5e";
const TEXT_DIM = "#626e82";
const GRID = "#1d2531";

/* --------------------------------------------------------------------------
   Regime series
   -------------------------------------------------------------------------- */

interface RegimeSeriesProps {
  series: SeriesPoint[];
  segments: Segment[];
  metric: Pick<MetricDefinition, "family" | "unit">;
  leagueRate: number;
  boundaryPosterior?: number[];
  height?: number;
  width?: number;
  showAxis?: boolean;
}

/**
 * A team's history for one metric, with the inferred regimes behind it.
 *
 * For a binomial metric the raw per-game values are 0 or 1, which plotted
 * directly is a barcode. What a coach needs to see is the level and where it
 * moved, so each regime is drawn as a flat band at its own rate with its
 * confidence interval shaded, and a short rolling mean is drawn over the top to
 * show the texture without pretending single games are meaningful.
 */
export function RegimeSeries({
  series,
  segments,
  metric,
  leagueRate,
  boundaryPosterior,
  height = 150,
  width = 760,
  showAxis = true,
}: RegimeSeriesProps) {
  if (series.length === 0) {
    return <p className="note">No games on record for this metric.</p>;
  }

  const padLeft = showAxis ? 44 : 6;
  const padRight = 10;
  const padTop = 10;
  const padBottom = showAxis ? 22 : 8;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  // Plot the rate, not the raw count. A metric with several trials per game
  // (five bans, three grubs) has values well outside [0, 1] and would leave
  // the axis entirely.
  const values = series.map((point) =>
    point.rate !== undefined ? point.rate : point.trials ? point.value / point.trials : point.value,
  );
  const isRate = metric.family === "binomial" || metric.unit === "share";
  const rawMin = isRate ? 0 : Math.min(...values);
  const rawMax = isRate ? 1 : Math.max(...values);
  const span = rawMax - rawMin || 1;
  const yMin = isRate ? 0 : rawMin - span * 0.12;
  const yMax = isRate ? 1 : rawMax + span * 0.12;

  const x = (index: number) =>
    padLeft + (series.length <= 1 ? plotW / 2 : (index / (series.length - 1)) * plotW);
  const y = (value: number) =>
    padTop + plotH - ((value - yMin) / (yMax - yMin)) * plotH;

  // Rolling mean over five games: enough to show shape, short enough to react.
  const window = Math.min(5, Math.max(2, Math.floor(series.length / 8)));
  const rolling = values.map((_value, index) => {
    const from = Math.max(0, index - window + 1);
    const slice = values.slice(from, index + 1);
    return slice.reduce((total, item) => total + item, 0) / slice.length;
  });
  const linePath = rolling
    .map((value, index) => `${index === 0 ? "M" : "L"}${x(index).toFixed(1)},${y(value).toFixed(1)}`)
    .join(" ");

  const ticks = isRate ? [0, 0.25, 0.5, 0.75, 1] : [yMin, (yMin + yMax) / 2, yMax];

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      width="100%"
      height={height}
      role="img"
      aria-label="Metric history with inferred regimes"
    >
      {ticks.map((tick) => (
        <g key={tick}>
          <line
            x1={padLeft}
            x2={width - padRight}
            y1={y(tick)}
            y2={y(tick)}
            stroke={GRID}
            strokeWidth={1}
          />
          {showAxis && (
            <text x={padLeft - 7} y={y(tick) + 3.5} fill={TEXT_DIM} fontSize={9} textAnchor="end">
              {isRate ? `${Math.round(tick * 100)}%` : tick.toFixed(0)}
            </text>
          )}
        </g>
      ))}

      {/* Regime bands: the level the detector believes the team was at. */}
      {segments.map((segment, index) => {
        const left = x(segment.start_index);
        const right = x(Math.max(segment.start_index, segment.end_index - 1));
        const bandWidth = Math.max(2, right - left);
        const hasInterval = segment.ci_low !== undefined && segment.ci_high !== undefined;
        const isCurrent = index === segments.length - 1;
        const color = isCurrent ? SIGNAL : MUTED;
        return (
          <g key={`${segment.start_index}-${segment.end_index}`}>
            {hasInterval && (
              <rect
                x={left}
                y={y(segment.ci_high as number)}
                width={bandWidth}
                height={Math.max(1, y(segment.ci_low as number) - y(segment.ci_high as number))}
                fill={color}
                opacity={isCurrent ? 0.14 : 0.08}
              />
            )}
            <line
              x1={left}
              x2={left + bandWidth}
              y1={y(segment.mean)}
              y2={y(segment.mean)}
              stroke={color}
              strokeWidth={isCurrent ? 2 : 1.5}
              opacity={isCurrent ? 1 : 0.6}
            />
          </g>
        );
      })}

      {/* League baseline, so a rate is never read in isolation. */}
      <line
        x1={padLeft}
        x2={width - padRight}
        y1={y(leagueRate)}
        y2={y(leagueRate)}
        stroke="#8b95aa"
        strokeWidth={1}
        strokeDasharray="3 4"
        opacity={0.7}
      />
      {showAxis && (
        <text x={width - padRight} y={y(leagueRate) - 4} fill={TEXT_DIM} fontSize={9} textAnchor="end">
          league {formatValue(leagueRate, metric)}
        </text>
      )}

      {/* Boundary probability, drawn on the same x-axis as a thin footprint. */}
      {boundaryPosterior && boundaryPosterior.length === series.length && (
        <g>
          {boundaryPosterior.map((probability, index) =>
            probability > 0.01 ? (
              <rect
                key={index}
                x={x(index) - 1.2}
                y={padTop + plotH - probability * (plotH * 0.3)}
                width={2.4}
                height={probability * (plotH * 0.3)}
                fill={SIGNAL}
                opacity={0.45}
              />
            ) : null,
          )}
        </g>
      )}

      <path d={linePath} fill="none" stroke="#e6ebf4" strokeWidth={1.4} opacity={0.75} />

      {/* Regime boundaries. */}
      {segments.slice(1).map((segment) => (
        <line
          key={`boundary-${segment.start_index}`}
          x1={x(segment.start_index)}
          x2={x(segment.start_index)}
          y1={padTop}
          y2={padTop + plotH}
          stroke={SIGNAL}
          strokeWidth={1.5}
          strokeDasharray="4 3"
        />
      ))}

      {showAxis && (
        <>
          <text x={padLeft} y={height - 6} fill={TEXT_DIM} fontSize={9}>
            game {series[0]?.team_game_index ?? 0}
          </text>
          <text
            x={width - padRight}
            y={height - 6}
            fill={TEXT_DIM}
            fontSize={9}
            textAnchor="end"
          >
            game {series[series.length - 1]?.team_game_index ?? 0}
          </text>
        </>
      )}
    </svg>
  );
}

/* --------------------------------------------------------------------------
   Sparkline
   -------------------------------------------------------------------------- */

/** Compact regime summary for a list row: segment levels plus the boundary. */
export function RegimeSpark({
  segments,
  observations,
  leagueRate,
  width = 180,
  height = 34,
}: {
  segments: Segment[];
  observations: number;
  leagueRate: number;
  width?: number;
  height?: number;
}) {
  if (segments.length === 0 || observations === 0) return null;
  const x = (index: number) => (index / Math.max(1, observations - 1)) * (width - 2) + 1;
  const y = (value: number) => height - 3 - value * (height - 8);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      <line
        x1={0}
        x2={width}
        y1={y(leagueRate)}
        y2={y(leagueRate)}
        stroke="#4a556b"
        strokeWidth={1}
        strokeDasharray="2 3"
      />
      {segments.map((segment, index) => {
        const isCurrent = index === segments.length - 1;
        return (
          <line
            key={segment.start_index}
            x1={x(segment.start_index)}
            x2={x(Math.max(segment.start_index, segment.end_index - 1))}
            y1={y(segment.mean)}
            y2={y(segment.mean)}
            stroke={isCurrent ? SIGNAL : "#5c6880"}
            strokeWidth={isCurrent ? 2.4 : 1.8}
            strokeLinecap="round"
          />
        );
      })}
      {segments.slice(1).map((segment, index) => {
        const previous = segments[index];
        return (
          <line
            key={`link-${segment.start_index}`}
            x1={x(segment.start_index)}
            x2={x(segment.start_index)}
            y1={y(previous.mean)}
            y2={y(segment.mean)}
            stroke={SIGNAL}
            strokeWidth={1.2}
            opacity={0.6}
          />
        );
      })}
    </svg>
  );
}

/* --------------------------------------------------------------------------
   Interval bar
   -------------------------------------------------------------------------- */

/** A rate with its confidence interval, against the league marker. */
export function IntervalBar({
  low,
  high,
  point,
  league,
  metric,
  width = 220,
}: {
  low: number;
  high: number;
  point: number;
  league: number;
  metric: Pick<MetricDefinition, "family" | "unit">;
  width?: number;
}) {
  const height = 26;
  const isRate = metric.family === "binomial" || metric.unit === "share";
  const domainLow = isRate ? 0 : Math.min(low, league) * 0.95;
  const domainHigh = isRate ? 1 : Math.max(high, league) * 1.05;
  const scale = (value: number) =>
    4 + ((value - domainLow) / (domainHigh - domainLow || 1)) * (width - 8);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} aria-hidden="true">
      <line x1={4} x2={width - 4} y1={height / 2} y2={height / 2} stroke={GRID} strokeWidth={6} />
      <line
        x1={scale(low)}
        x2={scale(high)}
        y1={height / 2}
        y2={height / 2}
        stroke={SIGNAL}
        strokeWidth={6}
        opacity={0.35}
      />
      <circle cx={scale(point)} cy={height / 2} r={4} fill={SIGNAL} />
      <line
        x1={scale(league)}
        x2={scale(league)}
        y1={3}
        y2={height - 3}
        stroke="#9aa4b8"
        strokeWidth={1.5}
        strokeDasharray="2 2"
      />
    </svg>
  );
}

/* --------------------------------------------------------------------------
   Depletion
   -------------------------------------------------------------------------- */

/** How much of each role's pick value survives into each game of a series. */
export function DepletionChart({
  depletion,
  width = 540,
  height = 220,
}: {
  depletion: { role: string; remaining_by_game: number[] }[];
  width?: number;
  height?: number;
}) {
  if (depletion.length === 0) {
    return <p className="note">No champion role metadata, so depletion cannot be modelled.</p>;
  }
  const games = Math.max(...depletion.map((role) => role.remaining_by_game.length));
  const padLeft = 38;
  const padBottom = 26;
  const padTop = 12;
  const plotW = width - padLeft - 12;
  const plotH = height - padTop - padBottom;
  const x = (index: number) => padLeft + (index / Math.max(1, games - 1)) * plotW;
  const y = (value: number) => padTop + plotH - value * plotH;

  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} role="img" aria-label="Fearless pool depletion by game">
      {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
        <g key={tick}>
          <line x1={padLeft} x2={width - 12} y1={y(tick)} y2={y(tick)} stroke={GRID} />
          <text x={padLeft - 6} y={y(tick) + 3.5} fill={TEXT_DIM} fontSize={9} textAnchor="end">
            {Math.round(tick * 100)}%
          </text>
        </g>
      ))}
      {/* The thin-pool threshold the model uses. */}
      <line
        x1={padLeft}
        x2={width - 12}
        y1={y(0.45)}
        y2={y(0.45)}
        stroke="#e0605f"
        strokeWidth={1}
        strokeDasharray="4 3"
        opacity={0.6}
      />
      <text x={width - 14} y={y(0.45) - 4} fill="#e0605f" fontSize={9} textAnchor="end" opacity={0.85}>
        thin
      </text>

      {depletion.map((role) => {
        const color = roleColor(role.role);
        const path = role.remaining_by_game
          .map((value, index) => `${index === 0 ? "M" : "L"}${x(index)},${y(value)}`)
          .join(" ");
        return (
          <g key={role.role}>
            <path d={path} fill="none" stroke={color} strokeWidth={2} />
            {role.remaining_by_game.map((value, index) => (
              <circle key={index} cx={x(index)} cy={y(value)} r={2.6} fill={color} />
            ))}
          </g>
        );
      })}

      {Array.from({ length: games }, (_value, index) => (
        <text key={index} x={x(index)} y={height - 8} fill={TEXT_DIM} fontSize={9} textAnchor="middle">
          G{index + 1}
        </text>
      ))}
    </svg>
  );
}

/* --------------------------------------------------------------------------
   Series arc
   -------------------------------------------------------------------------- */

/** One metric's rate by game number inside a series, with intervals. */
export function ArcChart({
  arc,
  metric,
  width = 320,
  height = 150,
}: {
  arc: ArcMetric;
  metric: Pick<MetricDefinition, "family" | "unit">;
  width?: number;
  height?: number;
}) {
  const points = arc.by_game;
  if (points.length === 0) return null;
  const padLeft = 40;
  const padBottom = 24;
  const padTop = 10;
  const plotW = width - padLeft - 12;
  const plotH = height - padTop - padBottom;
  const isRate = metric.family === "binomial" || metric.unit === "share";

  const allValues = points.flatMap((point) => [
    point.rate,
    point.ci_low ?? point.rate,
    point.ci_high ?? point.rate,
  ]);
  const yMin = isRate ? 0 : Math.min(...allValues) * 0.95;
  const yMax = isRate ? 1 : Math.max(...allValues) * 1.05;
  const x = (index: number) =>
    padLeft + (points.length <= 1 ? plotW / 2 : (index / (points.length - 1)) * plotW);
  const y = (value: number) =>
    padTop + plotH - ((value - yMin) / (yMax - yMin || 1)) * plotH;

  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} role="img" aria-label={`${arc.metric_label} by game number`}>
      {(isRate ? [0, 0.5, 1] : [yMin, (yMin + yMax) / 2, yMax]).map((tick) => (
        <g key={tick}>
          <line x1={padLeft} x2={width - 12} y1={y(tick)} y2={y(tick)} stroke={GRID} />
          <text x={padLeft - 6} y={y(tick) + 3.5} fill={TEXT_DIM} fontSize={9} textAnchor="end">
            {isRate ? `${Math.round(tick * 100)}%` : tick.toFixed(0)}
          </text>
        </g>
      ))}

      {/* The pre-specified early/late boundary. */}
      {points.some((point) => point.game_number >= 3) && (
        <line
          x1={x(points.findIndex((point) => point.game_number >= 3)) - 0.5}
          x2={x(points.findIndex((point) => point.game_number >= 3)) - 0.5}
          y1={padTop}
          y2={padTop + plotH}
          stroke="#4a556b"
          strokeDasharray="3 3"
        />
      )}

      {points.map((point, index) =>
        point.ci_low !== undefined && point.ci_high !== undefined ? (
          <line
            key={`ci-${point.game_number}`}
            x1={x(index)}
            x2={x(index)}
            y1={y(point.ci_high)}
            y2={y(point.ci_low)}
            stroke={SIGNAL}
            strokeWidth={5}
            opacity={0.22}
            strokeLinecap="round"
          />
        ) : null,
      )}

      <path
        d={points.map((point, index) => `${index === 0 ? "M" : "L"}${x(index)},${y(point.rate)}`).join(" ")}
        fill="none"
        stroke={SIGNAL}
        strokeWidth={1.8}
      />
      {points.map((point, index) => (
        <circle key={point.game_number} cx={x(index)} cy={y(point.rate)} r={3} fill={SIGNAL} />
      ))}
      {points.map((point, index) => (
        <text key={`label-${point.game_number}`} x={x(index)} y={height - 8} fill={TEXT_DIM} fontSize={9} textAnchor="middle">
          G{point.game_number}
        </text>
      ))}
    </svg>
  );
}

/* --------------------------------------------------------------------------
   Calibration
   -------------------------------------------------------------------------- */

/** Predicted against observed, for the draft model's reliability diagram. */
export function CalibrationChart({
  bins,
  width = 300,
  height = 240,
}: {
  bins: { predicted: number; observed: number; n: number }[];
  width?: number;
  height?: number;
}) {
  if (bins.length === 0) return <p className="note">No calibration bins available.</p>;
  const pad = 34;
  const plot = Math.min(width, height) - pad - 12;
  const x = (value: number) => pad + value * plot;
  const y = (value: number) => pad + plot - value * plot;
  const maxN = Math.max(...bins.map((bin) => bin.n));

  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} role="img" aria-label="Calibration of predicted against observed win rate">
      {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
        <g key={tick}>
          <line x1={pad} x2={pad + plot} y1={y(tick)} y2={y(tick)} stroke={GRID} />
          <text x={pad - 6} y={y(tick) + 3.5} fill={TEXT_DIM} fontSize={9} textAnchor="end">
            {Math.round(tick * 100)}
          </text>
          <text x={x(tick)} y={pad + plot + 14} fill={TEXT_DIM} fontSize={9} textAnchor="middle">
            {Math.round(tick * 100)}
          </text>
        </g>
      ))}
      <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} stroke="#4a556b" strokeDasharray="4 3" />
      <path
        d={bins.map((bin, index) => `${index === 0 ? "M" : "L"}${x(bin.predicted)},${y(bin.observed)}`).join(" ")}
        fill="none"
        stroke={SIGNAL}
        strokeWidth={1.6}
      />
      {bins.map((bin, index) => (
        <circle
          key={index}
          cx={x(bin.predicted)}
          cy={y(bin.observed)}
          r={3 + (bin.n / maxN) * 3}
          fill={SIGNAL}
          opacity={0.85}
        />
      ))}
      <text x={pad + plot / 2} y={height - 4} fill={TEXT_DIM} fontSize={9} textAnchor="middle">
        predicted win % (blue side)
      </text>
    </svg>
  );
}

/* --------------------------------------------------------------------------
   Skill bars
   -------------------------------------------------------------------------- */

/** A signed skill score as a bar either side of zero. */
export function SkillBar({ skill, width = 120 }: { skill: number | null; width?: number }) {
  const height = 14;
  if (skill === null) {
    return <span className="dim">–</span>;
  }
  const clamped = Math.max(-0.3, Math.min(0.3, skill));
  const mid = width / 2;
  const length = (Math.abs(clamped) / 0.3) * (width / 2 - 2);
  const positive = clamped >= 0;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      <line x1={0} x2={width} y1={height / 2} y2={height / 2} stroke={GRID} strokeWidth={6} />
      <line
        x1={positive ? mid : mid - length}
        x2={positive ? mid + length : mid}
        y1={height / 2}
        y2={height / 2}
        stroke={positive ? "#3ddc97" : "#e0605f"}
        strokeWidth={6}
      />
      <line x1={mid} x2={mid} y1={1} y2={height - 1} stroke="#7c879c" strokeWidth={1} />
    </svg>
  );
}

/** Horizontal probability meter used for the drift confidence column. */
export function ProbabilityMeter({ value, label }: { value: number; label?: string }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 108 }}>
      <div className="bar-track" style={{ flex: 1 }}>
        <div
          className="bar-fill"
          style={{
            width: `${Math.round(value * 100)}%`,
            background: value >= 0.8 ? SIGNAL : value >= 0.5 ? "#f2b434" : "#8b95aa",
          }}
        />
      </div>
      <span className="mono dim" style={{ fontSize: 11, minWidth: 30, textAlign: "right" }}>
        {label ?? percent(value)}
      </span>
    </div>
  );
}
