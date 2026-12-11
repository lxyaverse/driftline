/**
 * The Drift Radar: the landing view.
 *
 * The question it answers is "what moved in the league", not "tell me about
 * one opponent". Findings are ranked by how much they should change
 * preparation, so the first row is the thing worth a meeting.
 */

import { useMemo, useState } from "react";

import { RegimeSpark, ProbabilityMeter } from "../components/charts";
import {
  Callout,
  Chip,
  EmptyState,
  ErrorState,
  Panel,
  ReliabilityChip,
  Skeletons,
  Stat,
  StatusChip,
} from "../components/ui";
import type { Finding, Meta } from "../lib/api";
import { api } from "../lib/api";
import {
  formatDate,
  formatDelta,
  formatValue,
  percent,
  signedPercent,
} from "../lib/format";
import { useAsync } from "../lib/useAsync";

type Filter = "all" | "recent" | "confirmed" | "reliable";

/**
 * A change older than this is history rather than news. A coach preparing for
 * next week cares what moved recently, and on a full season of data almost
 * every detectable shift is weeks old, so without this filter the radar reads
 * as a list of things that already happened.
 */
const RECENT_GAMES = 25;

export function RadarPage({
  meta,
  onOpenTeam,
}: {
  meta: Meta;
  onOpenTeam: (teamId: string, metric?: string) => void;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const radar = useAsync(() => api.radar(40), []);

  const metricsByKey = useMemo(
    () => new Map(meta.metrics.map((metric) => [metric.key, metric])),
    [meta.metrics],
  );

  const findings = useMemo(() => {
    const all = radar.data?.findings ?? [];
    if (filter === "recent") {
      return all.filter(
        (finding) =>
          finding.games_since_change !== null &&
          finding.games_since_change <= RECENT_GAMES,
      );
    }
    if (filter === "confirmed") {
      return all.filter((finding) => finding.status === "shift_confirmed");
    }
    if (filter === "reliable") {
      return all.filter(
        (finding) =>
          finding.reliability?.tier === "high" || finding.reliability?.tier === "medium",
      );
    }
    return all;
  }, [radar.data, filter]);

  const counts = useMemo(() => {
    const all = radar.data?.findings ?? [];
    return {
      confirmed: all.filter((f) => f.status === "shift_confirmed").length,
      possible: all.filter((f) => f.status === "shift_possible").length,
      watch: all.filter((f) => f.status === "watch").length,
      reliable: all.filter(
        (f) => f.reliability?.tier === "high" || f.reliability?.tier === "medium",
      ).length,
      recent: all.filter(
        (f) => f.games_since_change !== null && f.games_since_change <= RECENT_GAMES,
      ).length,
    };
  }, [radar.data]);

  return (
    <div className="page">
      <header className="page__head">
        <h1 className="page__title">Drift radar</h1>
        <p className="page__sub">
          What changed about each team, and when. Ranked by confidence in the change, how
          large it was, and how recent, so the top of the list is what is worth preparing
          against this week. A season average describes a team that no longer exists; this
          describes the one you are about to play.
        </p>
      </header>

      <div className="grid grid--4">
        <Stat
          label="Confirmed shifts"
          value={radar.loading ? "–" : counts.confirmed}
          hint={`At or above ${percent(meta.settings.changepoint_threshold)} confidence`}
          tone="signal"
        />
        <Stat
          label="Likely shifts"
          value={radar.loading ? "–" : counts.possible}
          hint="More likely than not, below the bar"
        />
        <Stat
          label={`Moved in the last ${RECENT_GAMES}`}
          value={radar.loading ? "–" : counts.recent}
          hint="Recent enough to still be news"
        />
        <Stat
          label="Backtested as usable"
          value={radar.loading ? "–" : counts.reliable}
          hint="Beat the league average out of sample"
          tone="good"
        />
      </div>

      <div className="section">
        <h2 className="section__title">Findings</h2>
        <Panel
          note={
            radar.data
              ? `${findings.length} shown of ${radar.data.count}`
              : "loading"
          }
          actions={
            <div className="segmented">
              <button
                type="button"
                aria-pressed={filter === "all"}
                onClick={() => setFilter("all")}
              >
                Everything
              </button>
              <button
                type="button"
                aria-pressed={filter === "recent"}
                onClick={() => setFilter("recent")}
              >
                Recent
              </button>
              <button
                type="button"
                aria-pressed={filter === "confirmed"}
                onClick={() => setFilter("confirmed")}
              >
                Confirmed
              </button>
              <button
                type="button"
                aria-pressed={filter === "reliable"}
                onClick={() => setFilter("reliable")}
              >
                Reliable only
              </button>
            </div>
          }
          bodyStyle={{ padding: 12 }}
        >
          {radar.loading && <Skeletons rows={6} />}
          {radar.error && <ErrorState error={radar.error} onRetry={radar.reload} />}
          {!radar.loading && !radar.error && findings.length === 0 && (
            <EmptyState
              title="Nothing to report"
              body={
                filter === "all"
                  ? "No team shows evidence of a change in any supported tendency. On a short dataset that is the expected answer rather than a problem."
                  : "No finding matches this filter. Try 'Everything'."
              }
            />
          )}
          <div className="findings">
            {findings.map((finding) => (
              <FindingRow
                key={`${finding.team_id}-${finding.metric}`}
                finding={finding}
                metric={metricsByKey.get(finding.metric)}
                onOpen={() => onOpenTeam(finding.team_id, finding.metric)}
              />
            ))}
          </div>
        </Panel>
      </div>

      <div className="section">
        <Callout>
          <strong>How to read a flag.</strong> The confidence bar is the posterior
          probability that this team's behaviour changed at all, from an exact Bayesian
          segmentation of their match history. The reliability chip is separate and comes
          from a walk-forward backtest: whether a claim about this tendency predicted the
          team's next games better than assuming the league average. A confirmed shift in
          a tendency that backtests as noise is a real change in something that was never
          predictive, and both halves are shown so that case is visible rather than hidden.
        </Callout>
      </div>
    </div>
  );
}

function FindingRow({
  finding,
  metric,
  onOpen,
}: {
  finding: Finding;
  metric?: { family: "binomial" | "continuous"; unit: string | null };
  onOpen: () => void;
}) {
  const shape = metric ?? { family: finding.family, unit: finding.unit };
  const tone =
    finding.status === "shift_confirmed"
      ? "confirmed"
      : finding.status === "shift_possible"
        ? "possible"
        : finding.status === "watch"
          ? "watch"
          : "stable";

  return (
    <button type="button" className={`finding finding--${tone}`} onClick={onOpen}>
      <div>
        <div className="finding__top">
          <span className="finding__team">{finding.team?.name ?? finding.team_id}</span>
          <span className="finding__metric">{finding.metric_label}</span>
          <StatusChip status={finding.status} />
          <ReliabilityChip reliability={finding.reliability} />
          {finding.games_since_change !== null && (
            <Chip
              kind="plain"
              title={
                finding.change_game?.played_at
                  ? `Around ${formatDate(finding.change_game.played_at)}`
                  : undefined
              }
            >
              {finding.games_since_change} games ago
              {finding.change_game?.played_at
                ? ` · ${formatDate(finding.change_game.played_at)}`
                : ""}
            </Chip>
          )}
        </div>
        <p className="finding__headline">{finding.headline}</p>
        {finding.reliability && finding.reliability.folds > 0 && (
          <div className="finding__receipt">{finding.reliability.summary}</div>
        )}
      </div>

      <div className="finding__chart">
        <RegimeSpark
          segments={finding.segments}
          observations={finding.observations}
          leagueRate={finding.league_rate}
        />
        <ProbabilityMeter value={finding.prob_change} />
        <div style={{ display: "flex", gap: 10, fontSize: 11 }}>
          <span className="mono dim">
            now {formatValue(finding.current?.rate ?? finding.overall?.rate, shape)}
          </span>
          {finding.delta !== 0 && finding.status !== "stable" && (
            <span
              className={`mono ${finding.delta > 0 ? "delta--up" : "delta--down"}`}
            >
              {formatDelta(finding.delta, shape)}
            </span>
          )}
          {finding.status === "stable" && (
            <span className="mono dim">vs league {signedPercent(finding.vs_league, 0)}</span>
          )}
        </div>
      </div>
    </button>
  );
}
