/**
 * The Fearless arc.
 *
 * A Fearless series is not five independent games. By game three a team is
 * drafting out of what is left of its comfort picks, and this view shows where
 * that pressure lands and what the team actually does about it.
 */

import { useMemo } from "react";

import { ArcChart, DepletionChart } from "../components/charts";
import {
  Callout,
  Chip,
  EmptyState,
  ErrorState,
  Loading,
  Panel,
} from "../components/ui";
import type { Meta } from "../lib/api";
import { api } from "../lib/api";
import { formatPValue, formatValue, percent, roleColor, titleCase } from "../lib/format";
import { useAsync } from "../lib/useAsync";

export function FearlessPage({
  meta,
  teamId,
  onSelectTeam,
}: {
  meta: Meta;
  teamId: string;
  onSelectTeam: (teamId: string) => void;
}) {
  const fearless = useAsync(() => api.fearless(teamId), [teamId]);
  const metricsByKey = useMemo(
    () => new Map(meta.metrics.map((metric) => [metric.key, metric])),
    [meta.metrics],
  );
  const team = meta.teams.find((item) => item.team_id === teamId);

  const significant = (fearless.data?.arc ?? []).filter(
    (arc) => arc.p_value !== null && arc.p_value < 0.15,
  );

  return (
    <div className="page">
      <header className="page__head">
        <div className="controls" style={{ marginBottom: 12 }}>
          <div className="field">
            <label className="field__label" htmlFor="fearless-team">
              Team
            </label>
            <select
              id="fearless-team"
              className="select"
              value={teamId}
              onChange={(event) => onSelectTeam(event.target.value)}
            >
              {meta.teams.map((item) => (
                <option key={item.team_id} value={item.team_id}>
                  {item.name}
                </option>
              ))}
            </select>
          </div>
        </div>
        <h1 className="page__title">Fearless arc — {team?.name ?? teamId}</h1>
        <p className="page__sub">
          Under Fearless draft every champion either side picks is gone for the rest of the
          series. A report built on season averages describes this team's game one and says
          nothing about their game four. This is the difference.
        </p>
      </header>

      {fearless.loading && <Loading what="pool depletion and the series arc" />}
      {fearless.error && <ErrorState error={fearless.error} onRetry={fearless.reload} />}

      {fearless.data && (
        <>
          <Callout>{fearless.data.summary}</Callout>

          <div className="section">
            <h2 className="section__title">Where the pressure lands</h2>
            <div className="grid" style={{ gridTemplateColumns: "minmax(380px, 1.3fr) 1fr" }}>
              <Panel
                title="Pool value remaining by game"
                note="share of this team's usual pick value still available"
              >
                <DepletionChart depletion={fearless.data.depletion} />
                <div className="legend" style={{ marginTop: 8 }}>
                  {fearless.data.depletion.map((role) => (
                    <span key={role.role}>
                      <i style={{ background: roleColor(role.role) }} />
                      {titleCase(role.role)}
                    </span>
                  ))}
                </div>
                <p className="note" style={{ marginTop: 10 }}>
                  Each role's recent picks give a frequency distribution. Fearless removes
                  picks in roughly order of preference, because a team plays its best
                  option first, so game <span className="mono">k</span> has had the top{" "}
                  <span className="mono">k − 1</span> removed. A role whose top two picks
                  are most of its history is thin by game three however many champions sit
                  below them.
                </p>
              </Panel>

              <Panel title="Roles by depth" note="thinnest first">
                <div className="scroll-x">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Role</th>
                        <th className="num">Pool</th>
                        <th className="num">G3</th>
                        <th className="num">G5</th>
                        <th>Thin from</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...fearless.data.depletion]
                        .sort(
                          (a, b) =>
                            (a.remaining_by_game[2] ?? 1) - (b.remaining_by_game[2] ?? 1),
                        )
                        .map((role) => (
                          <tr key={role.role}>
                            <td>
                              <span
                                style={{
                                  display: "inline-block",
                                  width: 8,
                                  height: 8,
                                  borderRadius: 2,
                                  background: roleColor(role.role),
                                  marginRight: 7,
                                }}
                              />
                              {titleCase(role.role)}
                            </td>
                            <td className="num">{role.pool_size}</td>
                            <td className="num">{percent(role.remaining_by_game[2])}</td>
                            <td className="num">{percent(role.remaining_by_game[4])}</td>
                            <td>
                              {role.thin_from_game ? (
                                <Chip kind={role.thin_from_game <= 3 ? "noise" : "low"}>
                                  G{role.thin_from_game}
                                </Chip>
                              ) : (
                                <span className="dim">holds</span>
                              )}
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
                {fearless.data.thin_roles_by_game_three.length > 0 && (
                  <Callout>
                    Thin by game three:{" "}
                    <strong>
                      {fearless.data.thin_roles_by_game_three.map(titleCase).join(", ")}
                    </strong>
                    . Banning into a thin role in games one and two compounds: it costs
                    them the pick now and removes the fallback later.
                  </Callout>
                )}
              </Panel>
            </div>
          </div>

          <div className="section">
            <h2 className="section__title">What changes from game three</h2>
            <Panel
              note={
                significant.length > 0
                  ? `${significant.length} ${
                      significant.length === 1 ? "tendency moves" : "tendencies move"
                    } at p < 0.15`
                  : "no tendency moves significantly"
              }
            >
              {fearless.data.arc.length === 0 ? (
                <EmptyState
                  title="No arc available"
                  body="This team has no metrics with enough observations in games three and later."
                />
              ) : (
                <div className="grid grid--3">
                  {fearless.data.arc.map((arc) => {
                    const shape =
                      metricsByKey.get(arc.metric) ?? {
                        family: arc.family as "binomial" | "continuous",
                        unit: arc.unit,
                      };
                    const strong = arc.p_value !== null && arc.p_value < 0.05;
                    return (
                      <div
                        key={arc.metric}
                        className="panel"
                        style={{
                          padding: 12,
                          borderColor: strong ? "var(--signal-dim)" : undefined,
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            alignItems: "baseline",
                            gap: 8,
                            marginBottom: 6,
                          }}
                        >
                          <strong style={{ fontSize: 13 }}>{arc.metric_label}</strong>
                          {arc.p_value !== null && (
                            <span
                              className="mono"
                              style={{
                                fontSize: 11,
                                color: strong ? "var(--good)" : "var(--text-dim)",
                                marginLeft: "auto",
                              }}
                            >
                              {formatPValue(arc.p_value)}
                            </span>
                          )}
                        </div>
                        <ArcChart arc={arc} metric={shape} />
                        <div
                          style={{
                            display: "flex",
                            gap: 12,
                            fontSize: 12,
                            marginTop: 6,
                          }}
                        >
                          <span className="dim">
                            G1–2 <span className="mono">{formatValue(arc.early_rate, shape)}</span>
                          </span>
                          <span className="dim">
                            G3+{" "}
                            <span className="mono" style={{ color: "var(--signal)" }}>
                              {formatValue(arc.late_rate, shape)}
                            </span>
                          </span>
                        </div>
                        {arc.note && (
                          <p className="note" style={{ marginTop: 8 }}>
                            {arc.note}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
              <p className="note" style={{ marginTop: 12 }}>
                The split at game three is fixed in advance rather than searched for, so
                these p-values mean what they say. Each is a two-proportion test of games
                one and two against three onward, pooled across every series this team has
                played.
              </p>
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
