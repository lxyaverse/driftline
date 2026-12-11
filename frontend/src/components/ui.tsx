/** Small shared pieces: chips, states, panels, and the data-source banner. */

import type { ReactNode } from "react";

import type { DriftStatus, Provenance, Reliability } from "../lib/api";
import { STATUS_CLASS, STATUS_LABEL } from "../lib/format";

export function Chip({
  kind,
  children,
  title,
}: {
  kind: string;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span className={`chip chip--${kind}`} title={title}>
      {children}
    </span>
  );
}

export function StatusChip({ status }: { status: DriftStatus }) {
  return <Chip kind={STATUS_CLASS[status]}>{STATUS_LABEL[status]}</Chip>;
}

export function ReliabilityChip({ reliability }: { reliability: Reliability | null }) {
  if (!reliability) return null;
  return (
    <Chip kind={reliability.tier} title={reliability.tier_explanation}>
      {reliability.tier_label}
    </Chip>
  );
}

/**
 * The data-source banner.
 *
 * Deliberately not dismissible. Its whole purpose is to make it impossible to
 * screenshot a synthetic number and present it as a real one, and a banner
 * that can be closed does not do that.
 */
export function DataBanner({ provenance }: { provenance: Provenance | null }) {
  if (!provenance) return null;
  return (
    <div className={`banner${provenance.is_synthetic ? "" : " banner--grid"}`}>
      <span className="banner__pill">{provenance.source}</span>
      <span>{provenance.banner}</span>
      {provenance.series !== null && (
        <span style={{ marginLeft: "auto", opacity: 0.75 }} className="mono">
          {provenance.series} series · {provenance.rows?.games ?? 0} games
        </span>
      )}
    </div>
  );
}

export function Panel({
  title,
  note,
  actions,
  children,
  bodyStyle,
}: {
  title?: string;
  note?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  bodyStyle?: React.CSSProperties;
}) {
  return (
    <section className="panel">
      {(title || note || actions) && (
        <header className="panel__head">
          {title && <h2 className="panel__title">{title}</h2>}
          {note && <span className="panel__note">{note}</span>}
          {actions && <div style={{ marginLeft: "auto" }}>{actions}</div>}
        </header>
      )}
      <div className="panel__body" style={bodyStyle}>
        {children}
      </div>
    </section>
  );
}

export function Stat({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: "signal" | "good" | "bad" | "muted";
}) {
  const color =
    tone === "signal"
      ? "var(--signal)"
      : tone === "good"
        ? "var(--good)"
        : tone === "bad"
          ? "var(--bad)"
          : undefined;
  return (
    <div className="stat">
      <div className="stat__label">{label}</div>
      <div className="stat__value" style={{ color }}>
        {value}
      </div>
      {hint && <div className="stat__hint">{hint}</div>}
    </div>
  );
}

export function Loading({ what }: { what: string }) {
  return (
    <div className="state">
      <div className="spinner" />
      <div className="state__title">Computing {what}</div>
      <div className="state__body">
        Segmentation and backtesting run over every team and metric. This is cached after
        the first request.
      </div>
    </div>
  );
}

export function Skeletons({ rows = 5 }: { rows?: number }) {
  return (
    <div className="findings">
      {Array.from({ length: rows }, (_value, index) => (
        <div key={index} className="skeleton" />
      ))}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: Error; onRetry?: () => void }) {
  return (
    <div className="state state--error">
      <div className="state__title">Something went wrong</div>
      <div className="state__body">{error.message}</div>
      {onRetry && (
        <button type="button" className="btn btn--sm" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, body }: { title: string; body: ReactNode }) {
  return (
    <div className="state">
      <div className="state__title">{title}</div>
      <div className="state__body">{body}</div>
    </div>
  );
}

export function Callout({ children }: { children: ReactNode }) {
  return <div className="callout">{children}</div>;
}
