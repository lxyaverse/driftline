/**
 * Typed client for the Driftline API.
 *
 * Types mirror the server's payloads rather than being invented here, so a
 * change to a response shape surfaces as a TypeScript error instead of an
 * `undefined` on screen. Every response carries a `provenance` block, which is
 * why it is part of the base type rather than optional.
 */

export interface Provenance {
  source: "GRID" | "SYNTHETIC" | string;
  built_at: string | null;
  series: number | null;
  rows: Record<string, number>;
  status: string;
  disclaimer: string | null;
  is_synthetic: boolean;
  banner: string;
}

export interface WithProvenance {
  provenance: Provenance;
}

export interface Rate {
  successes: number;
  trials: number;
  rate: number;
  ci_low: number;
  ci_high: number;
  ci_width: number;
  confidence: number;
}

export interface MetricDefinition {
  key: string;
  label: string;
  family: "binomial" | "continuous";
  group: string;
  description: string;
  interpretation: string;
  requires: string[];
  direction: string;
  unit: string | null;
  min_sample: number;
}

export interface TeamSummary {
  team_id: string;
  name: string;
  code: string | null;
  games: number;
  wins: number;
  win_rate: number | null;
  last_played?: string | null;
}

export interface Meta extends WithProvenance {
  metrics: MetricDefinition[];
  default_drift_metrics: string[];
  availability: {
    available: string[];
    withheld: Record<string, string[]>;
    capabilities: Record<string, boolean>;
  };
  teams: TeamSummary[];
  tournaments: { tournament_id: string; name: string; series: number }[];
  patches: string[];
  home_team_id: string | null;
  settings: {
    min_sample: number;
    changepoint_threshold: number;
    persistence_horizon: number;
  };
}

export interface Reliability {
  team_id: string;
  metric: string;
  metric_label: string;
  folds: number;
  observations: number;
  mean_squared_error: number | null;
  baseline_mean_squared_error: number | null;
  error_is_brier_score: boolean;
  skill: number | null;
  hit_rate: number | null;
  hits: number;
  directional_folds: number;
  hit_ci: [number, number] | null;
  mean_abs_error: number | null;
  tier: "high" | "medium" | "low" | "noise" | "untested";
  tier_label: string;
  tier_explanation: string;
  summary: string;
  folds_detail?: BacktestFold[];
}

export interface BacktestFold {
  fold_index: number;
  team_game_index: number;
  played_at: string | null;
  train_games: number;
  prediction: number;
  league_reference: number;
  realised: number;
  weight: number;
}

export interface SeriesPoint {
  team_game_index: number;
  value: number;
  /** Trials behind `value`. More than one for metrics scored per ban or per grub. */
  trials?: number;
  /** `value / trials`: the figure to plot and show, never the raw count. */
  rate?: number;
  game_key: string;
  played_at: string | null;
  opponent_id: string | null;
  side: string | null;
  series_id: string;
  game_number: number | null;
  patch: string | null;
  won: boolean | null;
  regime?: "before" | "after";
  is_boundary?: boolean;
}

export interface Segment {
  start_index: number;
  end_index: number;
  games: number;
  mean: number;
  successes?: number;
  trials?: number;
  ci_low?: number;
  ci_high?: number;
}

export type DriftStatus =
  | "shift_confirmed"
  | "shift_possible"
  | "watch"
  | "stable"
  | "insufficient_sample";

export interface Finding {
  team_id: string;
  team?: TeamSummary;
  metric: string;
  metric_label: string;
  metric_group: string;
  family: "binomial" | "continuous";
  unit: string | null;
  status: DriftStatus;
  observations: number;
  prob_change: number;
  headline: string;
  interpretation: string;
  priority: number;
  league_rate: number;
  league_trials: number;
  vs_league: number;
  league_separated: boolean;
  delta: number;
  change_index: number | null;
  change_team_game_index: number | null;
  change_window: { low: number | null; high: number | null };
  games_since_change: number | null;
  observations_since_change: number | null;
  change_game: SeriesPoint | null;
  overall: Rate | null;
  current: Rate | null;
  previous: Rate | null;
  segments: Segment[];
  segment_count_posterior: number[];
  review_games: SeriesPoint[];
  reliability: Reliability | null;
  series?: SeriesPoint[];
  boundary_posterior?: number[];
}

export interface RadarResponse extends WithProvenance {
  count: number;
  findings: Finding[];
  legend: Record<string, string>;
}

export interface TeamDriftResponse extends WithProvenance {
  team: TeamSummary;
  findings: Finding[];
}

export interface MetricDetailResponse extends WithProvenance {
  team: TeamSummary;
  finding: Finding;
}

export interface Comparison {
  team_id: string;
  metric: string;
  metric_label?: string;
  family?: string;
  unit?: string | null;
  status: string;
  message?: string;
  basis?: string;
  split_index?: number;
  split_team_game_index?: number;
  split_game?: SeriesPoint;
  before?: Rate;
  after?: Rate;
  before_label?: string;
  after_label?: string;
  delta?: number;
  separated?: boolean;
  test?: string;
  z?: number;
  t?: number;
  p_value?: number;
  verdict?: string;
}

export interface MetricReliabilityRow {
  metric: string;
  metric_label: string;
  metric_group: string;
  teams_tested: number;
  folds?: number;
  mean_skill?: number;
  median_skill?: number;
  teams_with_positive_skill?: number;
  hit_rate?: number | null;
  hit_ci?: [number, number] | null;
  directional_folds?: number;
  tier: string;
  tier_label: string;
}

export interface RoleDepletion {
  role: string;
  pool_size: number;
  remaining_by_game: number[];
  thin_from_game: number | null;
  top_picks: { character_id: string; name: string; picks: number; share: number }[];
  picks: { character_id: string; name: string; picks: number; share: number }[];
}

export interface ArcMetric {
  metric: string;
  metric_label: string;
  family: string;
  unit: string | null;
  by_game: {
    game_number: number;
    games: number;
    rate: number;
    ci_low?: number;
    ci_high?: number;
  }[];
  early_rate: number | null;
  late_rate: number | null;
  early_trials: number;
  late_trials: number;
  delta: number | null;
  p_value: number | null;
  separated: boolean;
  note: string;
}

export interface FearlessResponse extends WithProvenance {
  team_id: string;
  depletion: RoleDepletion[];
  arc: ArcMetric[];
  thin_roles_by_game_three: string[];
  summary: string;
}

export interface RemainingRole {
  role: string;
  pool_size: number;
  available_count: number;
  available_top_picks: { character_id: string; name: string; share: number }[];
  removed_picks: { character_id: string; name: string; share: number }[];
  share_removed: number;
  share_remaining: number;
  status: "thin" | "healthy";
}

export interface RemainingResponse extends WithProvenance {
  team_id: string;
  roles: RemainingRole[];
  weakest_role: string | null;
}

export interface DraftOption {
  character_id: string;
  name: string;
  role: string | null;
  action: "pick" | "ban";
  win_probability: number;
  delta: number;
  delta_stderr: number;
  significant: boolean;
  opponent_pick_rate: number;
  own_pick_rate: number;
  fearless_cost: number;
  reasons: string[];
}

export interface DraftResponse extends WithProvenance {
  status: string;
  phase?: string;
  on_the_clock?: "blue" | "red";
  action?: "pick" | "ban";
  base_win_probability?: number;
  base_stderr?: number;
  blue_team_id?: string;
  red_team_id?: string;
  game_number?: number;
  fearless_locked_out?: number;
  rollouts_per_option?: number;
  options_with_significant_delta?: number;
  pick_rate_basis?: {
    acting_team_games: number;
    opponent_games: number;
    definition: string;
  };
  options: DraftOption[];
  remaining?: { blue: RemainingResponse; red: RemainingResponse };
  state?: Record<string, unknown>;
  caveat?: string;
  model?: { test_auc: number | null; test_brier_skill: number | null };
}

export interface ModelResponse extends WithProvenance {
  model: {
    status?: string;
    rows?: number;
    split_type?: string;
    train?: Record<string, number | string>;
    test?: Record<string, number | string>;
    calibration?: {
      bin_low: number;
      bin_high: number;
      n: number;
      predicted: number;
      observed: number;
    }[];
    top_features?: { feature: string; weight: number }[];
    regularisation?: {
      selected_C: number;
      selection: string;
      grid: { C: number; cv_log_loss: number }[];
    };
    honest_note?: string;
  };
}

export interface ValidationResponse extends WithProvenance {
  validation: {
    status: string;
    source: string;
    coverage: Record<string, number | null>;
    metrics_supported: string[];
    changepoint_recall: {
      status: string;
      reason?: string;
      scripted_changes?: number;
      confirmed?: number;
      flagged_at_or_above_possible?: number;
      surfaced_at_or_above_watch?: number;
      located_within_tolerance?: number;
      timing_tolerance_games?: number;
      median_timing_error?: number | null;
      truth_inside_credible_window?: number;
      window_test_significant?: number;
      note?: string;
      detail?: Record<string, unknown>[];
    };
    false_positive_rate: {
      status: string;
      threshold?: number;
      by_length?: {
        games: number;
        trials: number;
        flagged: number;
        false_positive_rate: number;
      }[];
      note?: string;
    };
    draft_model_ceiling: {
      status: string;
      reason?: string;
      games?: number;
      ceilings_auc?: Record<string, number>;
      variance_share?: Record<string, number>;
      model_test_auc?: number;
      model_train_auc?: number;
      share_of_available_signal_captured?: number;
      note?: string;
    };
    verdict: { summary: string[] };
  };
}

export interface SeriesListResponse extends WithProvenance {
  series: {
    series_id: string;
    tournament_name: string | null;
    started_at: string | null;
    game_count: number | null;
    team_a: { team_id: string; name: string };
    team_b: { team_id: string; name: string };
  }[];
}

export interface SeriesDetailResponse extends WithProvenance {
  series_id: string;
  status: string;
  team_names: Record<string, string>;
  champions_used: string[];
  fearless_locked_out: number;
  games: {
    game_number: number;
    game_key: string;
    blue_team_id: string | null;
    red_team_id: string | null;
    winner_team_id: string | null;
    duration_min: number | null;
    patch: string | null;
    started_at: string | null;
    draft: {
      team_id: string;
      side: string | null;
      action: string;
      order_index: number | null;
      character_id: string;
      name: string | null;
      role: string | null;
    }[];
  }[];
}

/** Raised for a non-2xx response, carrying the server's own message. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      headers: { "Content-Type": "application/json" },
      ...init,
    });
  } catch {
    throw new ApiError(
      "Could not reach the Driftline API. Start it with 'driftline serve'.",
      0,
    );
  }

  if (!response.ok) {
    let detail = `Request failed with status ${response.status}.`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (Array.isArray(body.detail)) {
        // FastAPI validation errors arrive as a list of field problems.
        detail = body.detail
          .map((item) => {
            const entry = item as { loc?: unknown[]; msg?: string };
            const where = Array.isArray(entry.loc) ? entry.loc.join(".") : "input";
            return `${where}: ${entry.msg ?? "invalid"}`;
          })
          .join("; ");
      }
    } catch {
      /* keep the generic message */
    }
    throw new ApiError(detail, response.status);
  }

  return (await response.json()) as T;
}

export const api = {
  meta: () => request<Meta>("/meta"),
  teams: () => request<{ teams: TeamSummary[] } & WithProvenance>("/teams"),
  radar: (limit = 30) => request<RadarResponse>(`/radar?limit=${limit}`),
  teamDrift: (teamId: string) =>
    request<TeamDriftResponse>(`/teams/${encodeURIComponent(teamId)}/drift`),
  metricDetail: (teamId: string, metric: string) =>
    request<MetricDetailResponse>(
      `/teams/${encodeURIComponent(teamId)}/drift/${encodeURIComponent(metric)}`,
    ),
  compare: (
    teamId: string,
    metric: string,
    options: { splitAt?: number; recentGames?: number; patch?: string } = {},
  ) => {
    const params = new URLSearchParams({ metric });
    if (options.splitAt !== undefined) params.set("split_at", String(options.splitAt));
    if (options.recentGames !== undefined)
      params.set("recent_games", String(options.recentGames));
    if (options.patch) params.set("patch", options.patch);
    return request<{ team: TeamSummary; comparison: Comparison } & WithProvenance>(
      `/teams/${encodeURIComponent(teamId)}/compare?${params.toString()}`,
    );
  },
  teamReliability: (teamId: string, includeFolds = false) =>
    request<{ team_id: string; metrics: Reliability[] } & WithProvenance>(
      `/teams/${encodeURIComponent(teamId)}/reliability?include_folds=${includeFolds}`,
    ),
  metricReliability: () =>
    request<
      {
        metrics: MetricReliabilityRow[];
        method: Record<string, string | number>;
      } & WithProvenance
    >("/reliability/metrics"),
  fearless: (teamId: string) =>
    request<FearlessResponse>(`/teams/${encodeURIComponent(teamId)}/fearless`),
  remaining: (teamId: string, used: string[]) =>
    request<RemainingResponse>(
      `/teams/${encodeURIComponent(teamId)}/remaining?used=${encodeURIComponent(used.join(","))}`,
    ),
  seriesList: (limit = 40, teamId?: string) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (teamId) params.set("team_id", teamId);
    return request<SeriesListResponse>(`/series?${params.toString()}`);
  },
  series: (seriesId: string) =>
    request<SeriesDetailResponse>(`/series/${encodeURIComponent(seriesId)}`),
  model: () => request<ModelResponse>("/model"),
  validation: () => request<ValidationResponse>("/validation"),
  draft: (body: Record<string, unknown>) =>
    request<DraftResponse>("/draft/recommend", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
