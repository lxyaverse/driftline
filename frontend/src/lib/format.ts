/**
 * Shared formatting.
 *
 * Centralised so that a rate reads the same on every screen. A metric is
 * either a proportion, which reads as a percentage, or a measurement in its
 * own unit, and the two must never be rendered the same way: "31.8" means
 * minutes for game length and would be nonsense for a first-drake rate.
 */

import type { DriftStatus, MetricDefinition } from "./api";

export function formatValue(
  value: number | null | undefined,
  metric?: Pick<MetricDefinition, "family" | "unit"> | null,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  if (!metric || metric.family === "binomial") return `${Math.round(value * 100)}%`;
  if (metric.unit === "min") return `${value.toFixed(1)} min`;
  if (metric.unit === "share") return `${Math.round(value * 100)}%`;
  return metric.unit ? `${value.toFixed(2)} ${metric.unit}` : value.toFixed(2);
}

export function formatDelta(
  value: number | null | undefined,
  metric?: Pick<MetricDefinition, "family" | "unit"> | null,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  const magnitude = Math.abs(value);
  if (!metric || metric.family === "binomial") {
    return `${sign}${Math.round(magnitude * 100)} pts`;
  }
  if (metric.unit === "min") return `${sign}${magnitude.toFixed(1)} min`;
  return `${sign}${magnitude.toFixed(2)}`;
}

export function percent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  return `${(value * 100).toFixed(digits)}%`;
}

export function signedPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  return `${sign}${(Math.abs(value) * 100).toFixed(digits)}%`;
}

export function formatPValue(value: number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  if (value < 0.0001) return "p < 0.0001";
  if (value < 0.001) return `p = ${value.toExponential(1)}`;
  return `p = ${value.toFixed(value < 0.01 ? 4 : 3)}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "–";
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export const STATUS_LABEL: Record<DriftStatus, string> = {
  shift_confirmed: "Shift confirmed",
  shift_possible: "Shift likely",
  watch: "Watch",
  stable: "Stable",
  insufficient_sample: "Too few games",
};

export const STATUS_CLASS: Record<DriftStatus, string> = {
  shift_confirmed: "confirmed",
  shift_possible: "possible",
  watch: "watch",
  stable: "stable",
  insufficient_sample: "insufficient",
};

export function titleCase(value: string): string {
  return value.replace(/(^|[\s_-])(\w)/g, (_match, prefix, letter) =>
    `${prefix === "_" || prefix === "-" ? " " : prefix}${letter.toUpperCase()}`,
  );
}

/** Role colours for the depletion chart. Fixed so a role keeps its colour. */
export const ROLE_COLORS: Record<string, string> = {
  top: "#ff9a62",
  jungle: "#3ddc97",
  mid: "#32d3e8",
  bot: "#f2b434",
  support: "#b48cff",
  unknown: "#8b95aa",
};

export function roleColor(role: string): string {
  return ROLE_COLORS[role.toLowerCase()] ?? ROLE_COLORS.unknown;
}
