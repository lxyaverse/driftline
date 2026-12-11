/**
 * The opponent dossier.
 *
 * Left: every tendency for the team, ranked. Right: the selected tendency in
 * full, with the game-by-game history, the regimes the detector inferred, the
 * backtest behind the claim, the games to review, and a pre-specified window
 * test for confirming a hypothesis the radar can only hint at.
 */

import { useEffect, useMemo, useState } from "react";

import { IntervalBar, ProbabilityMeter, RegimeSeries } from "../components/charts";
import {
  Callout,
  Chip,
  EmptyState,
  ErrorState,
  Loading,
  Panel,
  ReliabilityChip,
  Stat,
  StatusChip,
} from "../components/ui";
import type { Meta } from "../lib/api";
import { api } from "../lib/api";
import {
  formatDate,
  formatDelta,
  formatPValue,
  formatValue,
  percent,
  signedPercent,
} from "../lib/format";
import { useAsync } from "../lib/useAsync";

export function TeamPage({
  meta,
  teamId,
  initialMetric,
  onSelectTeam,
}: {
  meta: Meta;
  teamId: string;
  initialMetric?: string;
  onSelectTeam: (teamId: string) => void;
}) {
  const [selected, setSelected] = useState<string | null>(initialMetric ?? null);
  const drift = useAsync(() => api.teamDrift(teamId), [teamId]);

  useEffect(() => {
    setSelected(initialMetric ?? null);
  }, [initialMetric, teamId]);

  const findings = drift.data?.findings ?? [];
  const activeMetric = selected ?? findings[0]?.metric ?? null;

  const metricsByKey = useMemo(
    () => new Map(meta.metrics.map((metric) => [metric.key, metric])),
    [meta.metrics],
  );

  return (
    <div className="page">
      <header className="page__head">
        <div className="controls" style={{ marginBottom: 12 }}>
          <div className="field">
            <label className="field__label" htmlFor="team-select">
              Team
            </label>
            <select
              id="team-select"
              className="select"
              value={teamId}
              onChange={(event) => onSelectTeam(event.target.value)}
            >
              {meta.teams.map((team) => (
                <option key={team.team_id} value={team.team_id}>
                  {team.name} ({team.games} games)
                </option>
              ))}
            </select>
          </div>
        </div>
        <h1 className="page__title">{drift.data?.team.name ?? teamId}</h1>
        <p className="page__sub">
          {drift.data
            ? `${drift.data.team.games} games on record, ${drift.data.team.wins} won (${percent(
                drift.data.team.win_rate,
              )}). Tendencies ranked by how much they should change your preparation.`
            : "Loading the dossier."}
        </p>
      </header>

      {drift.loading && <Loading what="this team's tendencies" />}
      {drift.error && <ErrorState error={drift.error} onRetry={drift.reload} />}

      {drift.data && (
        <div className="grid" style={{ gridTemplateColumns: "minmax(320px, 400px) 1fr" }}>
          <Panel title="Tendencies" note={`${findings.length} metrics`} bodyStyle={{ padding: 8 }}>
            <div className="findings">
              {findings.map((finding) => {
                const shape = metricsByKey.get(finding.metric) ?? {
                  family: finding.family,
                  unit: finding.unit,
                };
                const active = finding.metric === activeMetric;
                return (
                  <button
                    key={finding.metric}
                    type="button"
                    className="finding"
                    style={{
                      gridTemplateColumns: "1fr",
                      borderColor: active ? "var(--signal-dim)" : undefined,
                      background: active ? "var(--panel-raised)" : undefined,
                      borderLeftColor:
                        finding.status === "shift_confirmed"
                          ? "var(--signal)"
                          : finding.status === "shift_possible"
                            ? "var(--possible)"
                            : finding.status === "watch"
                              ? "var(--watch)"
                              : "var(--stable)",
                    }}
                    onClick={() => setSelected(finding.metric)}
                  >
                    <div className="finding__top" style={{ marginBottom: 2 }}>
                      <span className="finding__team">{finding.metric_label}</span>
                      <ReliabilityChip reliability={finding.reliability} />
                    </div>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 10,
                        marginTop: 4,
                      }}
                    >
                      <span className="mono" style={{ fontSize: 15 }}>
                        {formatValue(finding.current?.rate ?? finding.overall?.rate, shape)}
                      </span>
                      <span className="dim" style={{ fontSize: 11 }}>
                        league {formatValue(finding.league_rate, shape)}
                      </span>
                      <div style={{ marginLeft: "auto", minWidth: 100 }}>
                        <ProbabilityMeter value={finding.prob_change} />
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </Panel>

          {activeMetric ? (
            <MetricDetail
              teamId={teamId}
              metric={activeMetric}
              meta={meta}
            />
          ) : (
            <Panel>
              <EmptyState
                title="No tendencies available"
                body="This dataset does not support any of the drift metrics for this team."
              />
            </Panel>
          )}
        </div>
      )}
    </div>
  );
}

function MetricDetail({
  teamId,
  metric,
  meta,
}: {
  teamId: string;
  metric: string;
  meta: Meta;
}) {
  const detail = useAsync(() => api.metricDetail(teamId, metric), [teamId, metric]);
  const definition = meta.metrics.find((item) => item.key === metric);

  if (detail.loading) return <Panel><Loading what="the segmentation" /></Panel>;
  if (detail.error)
    return (
      <Panel>
        <ErrorState error={detail.error} onRetry={detail.reload} />
      </Panel>
    );
  if (!detail.data) return null;

  const finding = detail.data.finding;
  const shape = definition ?? { family: finding.family, unit: finding.unit };
  const reliability = finding.reliability;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <Panel
        title={finding.metric_label}
        note={definition?.description}
        actions={
          <div style={{ display: "flex", gap: 6 }}>
            <StatusChip status={finding.status} />
            <ReliabilityChip reliability={reliability} />
          </div>
        }
      >
        <p style={{ margin: "0 0 14px", fontSize: 15, lineHeight: 1.5 }}>{finding.headline}</p>

        <RegimeSeries
          series={finding.series ?? []}
          segments={finding.segments}
          metric={shape}
          leagueRate={finding.league_rate}
          boundaryPosterior={finding.boundary_posterior}
        />

        <div className="legend" style={{ marginTop: 8 }}>
          <span>
            <i style={{ background: "#32d3e8" }} /> current regime
          </span>
          <span>
            <i style={{ background: "#3f4a5e" }} /> earlier regime
          </span>
          <span>
            <i style={{ background: "#e6ebf4" }} /> 5-game rolling mean
          </span>
          <span>
            <i style={{ background: "#8b95aa" }} /> league average
          </span>
          <span>
            <i style={{ background: "rgba(50,211,232,0.45)" }} /> probability the regime
            changed here
          </span>
        </div>

        <div className="grid grid--3" style={{ marginTop: 16 }}>
          <Stat
            label="Now"
            value={formatValue(finding.current?.rate, shape)}
            hint={
              finding.current
                ? `${finding.current.successes}/${finding.current.trials} · 95% CI ${formatValue(
                    finding.current.ci_low,
                    shape,
                  )} to ${formatValue(finding.current.ci_high, shape)}`
                : undefined
            }
            tone="signal"
          />
          <Stat
            label="Before the change"
            value={formatValue(finding.previous?.rate, shape)}
            hint={
              finding.previous
                ? `${finding.previous.successes}/${finding.previous.trials} observations`
                : "No earlier regime detected"
            }
          />
          <Stat
            label="League average"
            value={formatValue(finding.league_rate, shape)}
            hint={`${finding.league_trials} league observations · this team is ${signedPercent(
              finding.vs_league,
              0,
            )}${finding.league_separated ? ", intervals do not overlap" : ""}`}
          />
        </div>

        {finding.current && (
          <div style={{ marginTop: 14 }}>
            <div className="field__label" style={{ marginBottom: 4 }}>
              Current rate against the league
            </div>
            <IntervalBar
              low={finding.current.ci_low}
              high={finding.current.ci_high}
              point={finding.current.rate}
              league={finding.league_rate}
              metric={shape}
            />
          </div>
        )}

        {definition && (
          <Callout>
            <strong>What a change here means.</strong> {definition.interpretation}
          </Callout>
        )}
      </Panel>

      <div className="grid grid--2">
        <Panel
          title="Receipts"
          note="walk-forward backtest"
        >
          {reliability && reliability.folds > 0 ? (
            <>
              <p style={{ margin: "0 0 12px" }}>{reliability.summary}</p>
              <dl className="kv">
                <dt>Skill over league average</dt>
                <dd
                  style={{
                    color:
                      (reliability.skill ?? 0) > 0.02
                        ? "var(--good)"
                        : (reliability.skill ?? 0) < -0.02
                          ? "var(--bad)"
                          : undefined,
                  }}
                >
                  {signedPercent(reliability.skill, 1)}
                </dd>
                <dt>Forward windows</dt>
                <dd>{reliability.folds}</dd>
                <dt>Direction held</dt>
                <dd>
                  {reliability.directional_folds > 0
                    ? `${reliability.hits}/${reliability.directional_folds}`
                    : "n/a"}
                  {reliability.hit_ci
                    ? ` (90% CI ${percent(reliability.hit_ci[0])}–${percent(
                        reliability.hit_ci[1],
                      )})`
                    : ""}
                </dd>
                <dt>
                  {reliability.error_is_brier_score ? "Brier score" : "Mean squared error"}
                </dt>
                <dd>
                  {reliability.mean_squared_error?.toFixed(4) ?? "–"} vs{" "}
                  {reliability.baseline_mean_squared_error?.toFixed(4) ?? "–"} baseline
                </dd>
              </dl>
              <Callout>{reliability.tier_explanation}</Callout>
            </>
          ) : (
            <EmptyState
              title="Not yet testable"
              body="A backtest needs enough history to train on a trailing window and still have games left to predict. This team does not have that yet for this metric."
            />
          )}
        </Panel>

        <WindowTest teamId={teamId} metric={metric} meta={meta} finding={finding} />
      </div>

      {finding.review_games.length > 0 && (
        <Panel
          title="Review queue"
          note="the games either side of the change"
        >
          <div className="scroll-x">
            <table className="table">
              <thead>
                <tr>
                  <th>Game</th>
                  <th>Date</th>
                  <th>Opponent</th>
                  <th>Side</th>
                  <th>Patch</th>
                  <th className="num">Value</th>
                  <th>Result</th>
                  <th>Regime</th>
                </tr>
              </thead>
              <tbody>
                {finding.review_games.map((game) => (
                  <tr
                    key={game.game_key}
                    style={
                      game.is_boundary
                        ? { background: "rgba(50, 211, 232, 0.07)" }
                        : undefined
                    }
                  >
                    <td className="mono">
                      {game.series_id}:{game.game_number}
                      {game.is_boundary && (
                        <span style={{ marginLeft: 6 }}>
                          <Chip kind="confirmed">change</Chip>
                        </span>
                      )}
                    </td>
                    <td className="dim">{formatDate(game.played_at)}</td>
                    <td>{game.opponent_id ?? "–"}</td>
                    <td className="dim">{game.side ?? "–"}</td>
                    <td className="dim mono">{game.patch ?? "–"}</td>
                    <td className="num">
                      {formatValue(
                        game.rate !== undefined
                          ? game.rate
                          : game.trials
                            ? game.value / game.trials
                            : game.value,
                        shape,
                      )}
                    </td>
                    <td className={game.won === null ? "dim" : game.won ? "" : "dim"}>
                      {game.won === null ? "–" : game.won ? "Win" : "Loss"}
                    </td>
                    <td className="dim">{game.regime}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="note" style={{ marginTop: 10 }}>
            Timing is uncertain by a few games even when the change itself is not. The
            credible window for this boundary is team game{" "}
            <span className="mono">{finding.change_window.low ?? "–"}</span> to{" "}
            <span className="mono">{finding.change_window.high ?? "–"}</span>, so watch
            across it rather than only the single flagged game.
          </p>
        </Panel>
      )}
    </div>
  );
}

function WindowTest({
  teamId,
  metric,
  meta,
  finding,
}: {
  teamId: string;
  metric: string;
  meta: Meta;
  finding: { change_team_game_index: number | null };
}) {
  const [mode, setMode] = useState<"recent" | "split" | "patch">("recent");
  const [recentGames, setRecentGames] = useState(15);
  const [splitAt, setSplitAt] = useState(finding.change_team_game_index ?? 20);
  const [patch, setPatch] = useState(meta.patches[meta.patches.length - 1] ?? "");
  const [submitted, setSubmitted] = useState(0);

  useEffect(() => {
    setSplitAt(finding.change_team_game_index ?? 20);
    setSubmitted(0);
  }, [finding.change_team_game_index, teamId, metric]);

  const options =
    mode === "recent"
      ? { recentGames }
      : mode === "split"
        ? { splitAt }
        : { patch };

  const test = useAsync(
    () => api.compare(teamId, metric, options),
    [teamId, metric, mode, recentGames, splitAt, patch, submitted],
    { enabled: submitted > 0 },
  );

  const comparison = test.data?.comparison;

  return (
    <Panel title="Confirm a hypothesis" note="pre-specified two-window test">
      <p className="note" style={{ marginTop: 0 }}>
        The radar scans every game for a boundary and pays for that search in statistical
        power. If you already have a hypothesis, there is no search to pay for: name the
        split and the same data is tested at full strength.
      </p>

      <div className="controls" style={{ marginTop: 12 }}>
        <div className="field">
          <span className="field__label">Split on</span>
          <div className="segmented">
            <button type="button" aria-pressed={mode === "recent"} onClick={() => setMode("recent")}>
              Last N
            </button>
            <button type="button" aria-pressed={mode === "split"} onClick={() => setMode("split")}>
              Game
            </button>
            <button type="button" aria-pressed={mode === "patch"} onClick={() => setMode("patch")}>
              Patch
            </button>
          </div>
        </div>

        {mode === "recent" && (
          <div className="field" style={{ minWidth: 110 }}>
            <label className="field__label" htmlFor="recent-games">
              Games
            </label>
            <input
              id="recent-games"
              className="input"
              type="number"
              min={3}
              max={80}
              value={recentGames}
              onChange={(event) => setRecentGames(Number(event.target.value))}
            />
          </div>
        )}

        {mode === "split" && (
          <div className="field" style={{ minWidth: 110 }}>
            <label className="field__label" htmlFor="split-at">
              From game
            </label>
            <input
              id="split-at"
              className="input"
              type="number"
              min={0}
              value={splitAt}
              onChange={(event) => setSplitAt(Number(event.target.value))}
            />
          </div>
        )}

        {mode === "patch" && (
          <div className="field">
            <label className="field__label" htmlFor="patch-select">
              Patch
            </label>
            <select
              id="patch-select"
              className="select"
              value={patch}
              onChange={(event) => setPatch(event.target.value)}
            >
              {meta.patches.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </div>
        )}

        <button
          type="button"
          className="btn btn--primary"
          onClick={() => setSubmitted((value) => value + 1)}
          disabled={test.loading}
        >
          {test.loading ? "Testing" : "Run test"}
        </button>
      </div>

      {test.error && <ErrorState error={test.error} />}

      {comparison && comparison.status === "ok" && (
        <div style={{ marginTop: 16 }}>
          <div className="grid grid--3">
            <Stat
              label="Before"
              value={comparison.before_label ?? "–"}
              hint={`${comparison.before?.successes}/${comparison.before?.trials}`}
            />
            <Stat
              label="After"
              value={comparison.after_label ?? "–"}
              hint={`${comparison.after?.successes}/${comparison.after?.trials}`}
              tone="signal"
            />
            <Stat
              label={comparison.test ?? "test"}
              value={formatPValue(comparison.p_value)}
              hint={comparison.separated ? "Intervals do not overlap" : "Intervals overlap"}
              tone={
                (comparison.p_value ?? 1) < 0.05
                  ? "good"
                  : (comparison.p_value ?? 1) < 0.15
                    ? undefined
                    : "muted"
              }
            />
          </div>
          <Callout>
            <strong>{comparison.verdict}</strong> Split taken {comparison.basis}, at team
            game <span className="mono">{comparison.split_team_game_index}</span>. Change
            of {formatDelta(comparison.delta, { family: "binomial", unit: null })} on this
            metric's own scale.
          </Callout>
        </div>
      )}

      {comparison && comparison.status !== "ok" && (
        <EmptyState title="Cannot test that split" body={comparison.message ?? comparison.status} />
      )}

      {submitted === 0 && !test.loading && (
        <p className="note" style={{ marginTop: 14 }}>
          Nothing run yet. The default split is the boundary the radar found, which is the
          natural hypothesis to confirm.
        </p>
      )}
    </Panel>
  );
}
