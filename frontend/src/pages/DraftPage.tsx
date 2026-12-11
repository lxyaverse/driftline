/**
 * The Fearless draft board.
 *
 * Loads a real series so the board starts from a genuine Fearless state, then
 * lets you walk the draft forward. Every option carries four numbers, not one:
 * how often each side plays the champion, what the model thinks the action is
 * worth, the Monte Carlo error on that estimate, and what a pick would cost the
 * team's pool for the rest of the series.
 */

import { useEffect, useMemo, useState } from "react";

import {
  Callout,
  Chip,
  EmptyState,
  ErrorState,
  Panel,
  Stat,
} from "../components/ui";
import type { DraftOption, Meta, RemainingResponse } from "../lib/api";
import { api } from "../lib/api";
import { percent, roleColor, titleCase } from "../lib/format";
import { useAsync } from "../lib/useAsync";

interface BoardState {
  bluePicks: string[];
  redPicks: string[];
  blueBans: string[];
  redBans: string[];
}

const EMPTY: BoardState = { bluePicks: [], redPicks: [], blueBans: [], redBans: [] };

export function DraftPage({ meta }: { meta: Meta }) {
  const seriesList = useAsync(() => api.seriesList(30), []);
  const [seriesId, setSeriesId] = useState<string | null>(null);
  const [gameNumber, setGameNumber] = useState(3);
  const [board, setBoard] = useState<BoardState>(EMPTY);

  useEffect(() => {
    if (!seriesId && seriesList.data?.series.length) {
      const multi = seriesList.data.series.find((item) => (item.game_count ?? 0) >= 3);
      setSeriesId((multi ?? seriesList.data.series[0]).series_id);
    }
  }, [seriesList.data, seriesId]);

  const series = useAsync(() => api.series(seriesId as string), [seriesId], {
    enabled: Boolean(seriesId),
  });

  // Champions locked out: everything picked in the games before the one being
  // drafted. This is what makes the board a Fearless board rather than a draft
  // tool that ignores the format.
  const { fearlessUsed, blueTeam, redTeam, names } = useMemo(() => {
    const detail = series.data;
    if (!detail) {
      return {
        fearlessUsed: [] as string[],
        blueTeam: null as string | null,
        redTeam: null as string | null,
        names: new Map<string, string>(),
      };
    }
    const used: string[] = [];
    const nameMap = new Map<string, string>();
    for (const game of detail.games) {
      for (const action of game.draft) {
        if (action.name) nameMap.set(action.character_id, action.name);
        if (action.action === "pick" && game.game_number < gameNumber) {
          used.push(action.character_id);
        }
      }
    }
    // Sides alternate after game one; use the recorded sides where we have the
    // game, and fall back to game one's sides when drafting beyond the series.
    const target =
      detail.games.find((game) => game.game_number === gameNumber) ?? detail.games[0];
    return {
      fearlessUsed: Array.from(new Set(used)),
      blueTeam: target?.blue_team_id ?? null,
      redTeam: target?.red_team_id ?? null,
      names: nameMap,
    };
  }, [series.data, gameNumber]);

  useEffect(() => {
    setBoard(EMPTY);
  }, [seriesId, gameNumber]);

  const canRecommend = Boolean(blueTeam && redTeam);
  const recommendation = useAsync(
    () =>
      api.draft({
        blue_team_id: blueTeam,
        red_team_id: redTeam,
        game_number: gameNumber,
        blue_picks: board.bluePicks,
        red_picks: board.redPicks,
        blue_bans: board.blueBans,
        red_bans: board.redBans,
        fearless_used: fearlessUsed,
        rollouts: 300,
        candidates: 14,
      }),
    [blueTeam, redTeam, gameNumber, board, fearlessUsed],
    { enabled: canRecommend },
  );

  const apply = (option: DraftOption) => {
    const payload = recommendation.data;
    if (!payload?.on_the_clock || !payload.action) return;
    setBoard((current) => {
      const next = { ...current };
      const key =
        payload.on_the_clock === "blue"
          ? payload.action === "ban"
            ? "blueBans"
            : "bluePicks"
          : payload.action === "ban"
            ? "redBans"
            : "redPicks";
      next[key as keyof BoardState] = [...current[key as keyof BoardState], option.character_id];
      return next;
    });
  };

  const teamName = (id: string | null) =>
    meta.teams.find((team) => team.team_id === id)?.name ?? id ?? "–";

  return (
    <div className="page">
      <header className="page__head">
        <h1 className="page__title">Fearless draft board</h1>
        <p className="page__sub">
          Loaded from a real series, so the lockout is real. Pick a game and the champions
          used earlier in that series are already gone. Options are ranked for whoever is
          on the clock, with the evidence behind each one.
        </p>
      </header>

      <div className="controls" style={{ marginBottom: 16 }}>
        <div className="field" style={{ minWidth: 280 }}>
          <label className="field__label" htmlFor="series-select">
            Series
          </label>
          <select
            id="series-select"
            className="select"
            value={seriesId ?? ""}
            onChange={(event) => setSeriesId(event.target.value)}
          >
            {(seriesList.data?.series ?? []).map((item) => (
              <option key={item.series_id} value={item.series_id}>
                {item.team_a.name} vs {item.team_b.name} · {item.game_count}g ·{" "}
                {item.tournament_name ?? ""}
              </option>
            ))}
          </select>
        </div>
        <div className="field" style={{ minWidth: 150 }}>
          <span className="field__label">Drafting game</span>
          <div className="segmented">
            {[1, 2, 3, 4, 5].map((number) => (
              <button
                key={number}
                type="button"
                aria-pressed={gameNumber === number}
                onClick={() => setGameNumber(number)}
              >
                G{number}
              </button>
            ))}
          </div>
        </div>
        <button
          type="button"
          className="btn btn--ghost"
          onClick={() => setBoard(EMPTY)}
          disabled={
            board.bluePicks.length +
              board.redPicks.length +
              board.blueBans.length +
              board.redBans.length ===
            0
          }
        >
          Reset board
        </button>
      </div>

      {seriesList.error && <ErrorState error={seriesList.error} onRetry={seriesList.reload} />}
      {series.error && <ErrorState error={series.error} onRetry={series.reload} />}

      {canRecommend && (
        <div className="grid grid--4" style={{ marginBottom: 14 }}>
          <Stat label="Blue side" value={teamName(blueTeam)} hint="first ban, first pick" />
          <Stat label="Red side" value={teamName(redTeam)} hint="last pick" />
          <Stat
            label="Locked out by Fearless"
            value={fearlessUsed.length}
            hint={`champions used in games 1–${Math.max(0, gameNumber - 1)}`}
            tone={fearlessUsed.length > 0 ? "signal" : "muted"}
          />
          <Stat
            label="Blue win probability"
            value={
              recommendation.data?.base_win_probability !== undefined
                ? percent(recommendation.data.base_win_probability, 1)
                : "–"
            }
            hint={
              recommendation.data?.base_stderr !== undefined
                ? `± ${(recommendation.data.base_stderr * 100).toFixed(2)} pts Monte Carlo error`
                : undefined
            }
          />
        </div>
      )}

      <div className="grid" style={{ gridTemplateColumns: "minmax(420px, 1.5fr) 1fr" }}>
        <Panel
          title={
            recommendation.data?.on_the_clock
              ? `${recommendation.data.on_the_clock === "blue" ? teamName(blueTeam) : teamName(redTeam)} to ${
                  recommendation.data.action
                }`
              : "Options"
          }
          note={
            recommendation.data?.phase
              ? `${titleCase(recommendation.data.phase)} · ${
                  recommendation.data.options_with_significant_delta ?? 0
                } of ${recommendation.data.options.length} options differ measurably`
              : undefined
          }
        >
          {!canRecommend && (
            <EmptyState title="Pick a series" body="Choose a series to load a draft state." />
          )}
          {recommendation.loading && <p className="note">Running rollouts…</p>}
          {recommendation.error && <ErrorState error={recommendation.error} />}
          {recommendation.data?.status === "draft_complete" && (
            <EmptyState
              title="Draft complete"
              body="All twenty actions are in. Reset the board to start again."
            />
          )}
          {recommendation.data?.options?.length ? (
            <div className="scroll-x">
              <table className="table">
                <thead>
                  <tr>
                    <th>Champion</th>
                    <th>Role</th>
                    <th className="num">Δ win %</th>
                    <th className="num">They play</th>
                    <th className="num">We play</th>
                    {recommendation.data.action === "pick" && (
                      <th className="num">Pool cost</th>
                    )}
                    <th>Why</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {recommendation.data.options.map((option) => (
                    <tr key={option.character_id}>
                      <td style={{ fontWeight: 560 }}>{option.name}</td>
                      <td>
                        {option.role && (
                          <span
                            className="mono"
                            style={{ color: roleColor(option.role), fontSize: 11 }}
                          >
                            {option.role}
                          </span>
                        )}
                      </td>
                      <td
                        className="num"
                        style={{
                          color: option.significant
                            ? option.delta > 0
                              ? "var(--good)"
                              : "var(--bad)"
                            : "var(--text-dim)",
                        }}
                        title={`± ${(option.delta_stderr * 100).toFixed(2)} points`}
                      >
                        {option.delta >= 0 ? "+" : "−"}
                        {Math.abs(option.delta * 100).toFixed(2)}
                        {!option.significant && <span className="dim"> ns</span>}
                      </td>
                      <td className="num">{percent(option.opponent_pick_rate)}</td>
                      <td className="num dim">{percent(option.own_pick_rate)}</td>
                      {recommendation.data?.action === "pick" && (
                        <td
                          className="num"
                          style={{
                            color:
                              option.fearless_cost >= 0.3 ? "var(--weak)" : undefined,
                          }}
                        >
                          {percent(option.fearless_cost)}
                        </td>
                      )}
                      <td className="note" style={{ maxWidth: 280 }}>
                        {option.reasons.join(" ")}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn--sm"
                          onClick={() => apply(option)}
                        >
                          {recommendation.data?.action === "ban" ? "Ban" : "Pick"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {recommendation.data?.caveat && (
            <Callout>
              <strong>Read the columns together.</strong> {recommendation.data.caveat} The
              model reaches a test AUC of{" "}
              <span className="mono">
                {recommendation.data.model?.test_auc ?? "–"}
              </span>{" "}
              on held-out games, so a two-point delta is a hint and a 30% pick rate is a
              fact. Options marked <span className="mono">ns</span> are inside Monte Carlo
              error and are ranked by pick frequency instead.
            </Callout>
          )}
        </Panel>

        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <Panel title="Board" note="this game">
            <BoardSummary
              label={teamName(blueTeam)}
              side="blue"
              picks={board.bluePicks}
              bans={board.blueBans}
              names={names}
            />
            <div style={{ height: 10 }} />
            <BoardSummary
              label={teamName(redTeam)}
              side="red"
              picks={board.redPicks}
              bans={board.redBans}
              names={names}
            />
          </Panel>

          {recommendation.data?.remaining && (
            <>
              <RemainingPanel
                title={`${teamName(blueTeam)} pool left`}
                remaining={recommendation.data.remaining.blue}
              />
              <RemainingPanel
                title={`${teamName(redTeam)} pool left`}
                remaining={recommendation.data.remaining.red}
              />
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function BoardSummary({
  label,
  side,
  picks,
  bans,
  names,
}: {
  label: string;
  side: "blue" | "red";
  picks: string[];
  bans: string[];
  names: Map<string, string>;
}) {
  const colour = side === "blue" ? "#62b4ff" : "#ff8a7a";
  return (
    <div>
      <div
        style={{
          fontSize: 12,
          fontWeight: 600,
          color: colour,
          marginBottom: 5,
        }}
      >
        {label}
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginBottom: 5 }}>
        {picks.length === 0 && <span className="dim" style={{ fontSize: 12 }}>no picks yet</span>}
        {picks.map((id) => (
          <Chip key={id} kind="plain">
            {names.get(id) ?? id}
          </Chip>
        ))}
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
        {bans.map((id) => (
          <span
            key={id}
            className="chip chip--stable"
            style={{ textDecoration: "line-through", opacity: 0.75 }}
          >
            {names.get(id) ?? id}
          </span>
        ))}
      </div>
    </div>
  );
}

function RemainingPanel({
  title,
  remaining,
}: {
  title: string;
  remaining: RemainingResponse;
}) {
  return (
    <Panel
      title={title}
      note={remaining.weakest_role ? `thinnest: ${remaining.weakest_role}` : undefined}
      bodyStyle={{ padding: 12 }}
    >
      <table className="table">
        <tbody>
          {remaining.roles.map((role) => (
            <tr key={role.role}>
              <td style={{ width: 70 }}>
                <span
                  style={{
                    display: "inline-block",
                    width: 8,
                    height: 8,
                    borderRadius: 2,
                    background: roleColor(role.role),
                    marginRight: 6,
                  }}
                />
                {role.role}
              </td>
              <td style={{ width: 70 }}>
                <div className="bar-track">
                  <div
                    className="bar-fill"
                    style={{
                      width: `${Math.round(role.share_remaining * 100)}%`,
                      background:
                        role.status === "thin" ? "var(--bad)" : "var(--good)",
                    }}
                  />
                </div>
              </td>
              <td className="num" style={{ width: 46 }}>
                {percent(role.share_remaining)}
              </td>
              <td className="note">
                {role.available_top_picks.length > 0
                  ? role.available_top_picks
                      .slice(0, 2)
                      .map((pick) => pick.name)
                      .join(", ")
                  : "nothing left in the pool"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
