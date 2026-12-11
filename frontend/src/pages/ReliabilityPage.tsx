/**
 * Reliability and validation.
 *
 * The page that answers "why should I believe any of this". Three parts: which
 * tendencies actually persist in this league, how the draft model performs on
 * held-out games, and how the change-point detector scores against known
 * ground truth.
 */

import { CalibrationChart, SkillBar } from "../components/charts";
import {
  Callout,
  Chip,
  EmptyState,
  ErrorState,
  Loading,
  Panel,
  Stat,
} from "../components/ui";
import { api } from "../lib/api";
import { percent, signedPercent } from "../lib/format";
import { useAsync } from "../lib/useAsync";

export function ReliabilityPage() {
  const reliability = useAsync(() => api.metricReliability(), []);
  const model = useAsync(() => api.model(), []);
  const validation = useAsync(() => api.validation(), []);

  return (
    <div className="page">
      <header className="page__head">
        <h1 className="page__title">Reliability</h1>
        <p className="page__sub">
          Every analytics tool reports rates. Almost none reports whether its rates are
          worth anything. This page is Driftline marking its own work: which tendencies
          survive a backtest, how the draft model does on games it never saw, and how the
          detector scores against changes whose timing is known.
        </p>
      </header>

      <div className="section">
        <h2 className="section__title">Which tendencies persist in this league</h2>
        <Panel
          note={
            reliability.data
              ? `walk-forward, horizon ${reliability.data.method.horizon_games} games, trailing window ${reliability.data.method.train_window_games}`
              : undefined
          }
        >
          {reliability.loading && <Loading what="the league-wide backtest" />}
          {reliability.error && (
            <ErrorState error={reliability.error} onRetry={reliability.reload} />
          )}
          {reliability.data && (
            <>
              <div className="scroll-x">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Tendency</th>
                      <th>Group</th>
                      <th className="num">Teams</th>
                      <th className="num">Windows</th>
                      <th>Skill over league average</th>
                      <th className="num">Mean</th>
                      <th className="num">Positive</th>
                      <th className="num">Direction held</th>
                      <th>Verdict</th>
                    </tr>
                  </thead>
                  <tbody>
                    {reliability.data.metrics.map((row) => (
                      <tr key={row.metric}>
                        <td style={{ fontWeight: 560 }}>{row.metric_label}</td>
                        <td className="dim">{row.metric_group}</td>
                        <td className="num">{row.teams_tested}</td>
                        <td className="num dim">{row.folds ?? "–"}</td>
                        <td>
                          <SkillBar skill={row.mean_skill ?? null} />
                        </td>
                        <td
                          className="num"
                          style={{
                            color:
                              (row.mean_skill ?? 0) > 0.02
                                ? "var(--good)"
                                : (row.mean_skill ?? 0) < -0.02
                                  ? "var(--bad)"
                                  : undefined,
                          }}
                        >
                          {signedPercent(row.mean_skill, 1)}
                        </td>
                        <td className="num dim">
                          {row.teams_with_positive_skill ?? "–"}/{row.teams_tested}
                        </td>
                        <td className="num dim">
                          {row.hit_rate !== null && row.hit_rate !== undefined
                            ? percent(row.hit_rate)
                            : "–"}
                        </td>
                        <td>
                          <Chip kind={row.tier}>{row.tier_label}</Chip>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Callout>
                <strong>Reading this table.</strong> {reliability.data.method.reading}{" "}
                Baseline: {reliability.data.method.baseline}. A row near zero is not a bug
                in the tool, it is the finding: a tendency the whole league is noisy on
                cannot be prepared against, however striking last month's number looked.
              </Callout>
            </>
          )}
        </Panel>
      </div>

      <div className="section">
        <h2 className="section__title">Draft win-probability model</h2>
        {model.loading && <Panel><Loading what="the model report" /></Panel>}
        {model.error && <Panel><ErrorState error={model.error} onRetry={model.reload} /></Panel>}
        {model.data && model.data.model.status === "not_trained" && (
          <Panel>
            <EmptyState
              title="Model not trained"
              body="Run 'driftline build' without --skip-model to train it."
            />
          </Panel>
        )}
        {model.data && model.data.model.test && (
          <div className="grid" style={{ gridTemplateColumns: "1fr minmax(300px, 380px)" }}>
            <Panel title="Held-out performance" note={model.data.model.split_type}>
              <div className="grid grid--4">
                <Stat
                  label="Test AUC"
                  value={String(model.data.model.test.auc ?? "–")}
                  hint={`${model.data.model.test.n} games never trained on`}
                  tone="signal"
                />
                <Stat
                  label="Train AUC"
                  value={String(model.data.model.train?.auc ?? "–")}
                  hint={`${model.data.model.train?.n} games`}
                />
                <Stat
                  label="Skill over base rate"
                  value={signedPercent(
                    Number(model.data.model.test.brier_skill ?? 0),
                    1,
                  )}
                  hint="Brier skill against always predicting the base rate"
                />
                <Stat
                  label="Accuracy"
                  value={percent(Number(model.data.model.test.accuracy ?? 0), 1)}
                  hint={`base rate ${percent(Number(model.data.model.test.base_rate ?? 0), 1)}`}
                />
              </div>

              {model.data.model.top_features && (
                <div style={{ marginTop: 18 }}>
                  <div className="field__label" style={{ marginBottom: 6 }}>
                    Strongest coefficients (standardised)
                  </div>
                  <table className="table">
                    <tbody>
                      {model.data.model.top_features.slice(0, 8).map((feature) => (
                        <tr key={feature.feature}>
                          <td className="mono" style={{ fontSize: 12 }}>
                            {feature.feature}
                          </td>
                          <td className="num" style={{ width: 80 }}>
                            {feature.weight > 0 ? "+" : "−"}
                            {Math.abs(feature.weight).toFixed(3)}
                          </td>
                          <td style={{ width: 130 }}>
                            <SkillBar skill={feature.weight} width={120} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {model.data.model.honest_note && (
                <Callout>{model.data.model.honest_note}</Callout>
              )}
            </Panel>

            <Panel title="Calibration" note="predicted against observed">
              <CalibrationChart bins={model.data.model.calibration ?? []} />
              <p className="note">
                Points on the dashed line mean the stated probability matches what
                happened. A model can rank well and still be miscalibrated, and only the
                second property makes a number safe to quote to a coach.
              </p>
              {model.data.model.regularisation && (
                <p className="note" style={{ marginTop: 8 }}>
                  Regularisation C ={" "}
                  <span className="mono">{model.data.model.regularisation.selected_C}</span>,
                  chosen by {model.data.model.regularisation.selection}.
                </p>
              )}
            </Panel>
          </div>
        )}
      </div>

      <div className="section">
        <h2 className="section__title">Detector validation</h2>
        {validation.loading && <Panel><Loading what="the validation report" /></Panel>}
        {validation.error && (
          <Panel>
            <EmptyState
              title="No validation report yet"
              body="Run 'driftline validate' to score the analytics against ground truth, then reload."
            />
          </Panel>
        )}
        {validation.data && (
          <ValidationPanels report={validation.data.validation} />
        )}
      </div>
    </div>
  );
}

function ValidationPanels({
  report,
}: {
  report: NonNullable<Awaited<ReturnType<typeof api.validation>>>["validation"];
}) {
  const recall = report.changepoint_recall;
  const falsePositives = report.false_positive_rate;
  const ceiling = report.draft_model_ceiling;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <Panel title="Verdict" note={`source: ${report.source}`}>
        <ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
          {report.verdict.summary.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </Panel>

      <div className="grid grid--2">
        <Panel
          title="Change-point recall"
          note={recall.status === "ok" ? `${recall.scripted_changes} known shifts` : recall.status}
        >
          {recall.status !== "ok" ? (
            <EmptyState title="Not available" body={recall.reason ?? ""} />
          ) : (
            <>
              <div className="grid grid--3">
                <Stat
                  label="Confirmed"
                  value={`${recall.confirmed}/${recall.scripted_changes}`}
                  hint="at the reporting threshold"
                  tone="signal"
                />
                <Stat
                  label="Timing error"
                  value={
                    recall.median_timing_error !== null &&
                    recall.median_timing_error !== undefined
                      ? `${recall.median_timing_error} games`
                      : "–"
                  }
                  hint="median distance from the true game"
                />
                <Stat
                  label="Inside credible window"
                  value={`${recall.truth_inside_credible_window}/${recall.scripted_changes}`}
                  hint="90% interval contained the truth"
                />
              </div>
              {recall.note && <Callout>{recall.note}</Callout>}
            </>
          )}
        </Panel>

        <Panel title="False positives" note="stationary sequences">
          {falsePositives.status !== "ok" ? (
            <EmptyState title="Not available" body="" />
          ) : (
            <>
              <table className="table">
                <thead>
                  <tr>
                    <th className="num">Season length</th>
                    <th className="num">Trials</th>
                    <th className="num">Flagged</th>
                    <th className="num">Rate</th>
                  </tr>
                </thead>
                <tbody>
                  {(falsePositives.by_length ?? []).map((row) => (
                    <tr key={row.games}>
                      <td className="num">{row.games} games</td>
                      <td className="num dim">{row.trials}</td>
                      <td className="num">{row.flagged}</td>
                      <td
                        className="num"
                        style={{
                          color:
                            row.false_positive_rate > 0.05 ? "var(--bad)" : "var(--good)",
                        }}
                      >
                        {percent(row.false_positive_rate, 1)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {falsePositives.note && (
                <p className="note" style={{ marginTop: 10 }}>
                  {falsePositives.note} Threshold:{" "}
                  <span className="mono">{percent(falsePositives.threshold ?? 0)}</span>.
                </p>
              )}
            </>
          )}
        </Panel>
      </div>

      {ceiling.status === "ok" && (
        <Panel
          title="How much signal is even there"
          note="draft model against the information available to it"
        >
          <div className="grid grid--4">
            <Stat
              label="Draft-time ceiling"
              value={String(ceiling.ceilings_auc?.knowable_at_draft ?? "–")}
              hint="AUC of everything knowable before the game starts"
            />
            <Stat
              label="Model test AUC"
              value={String(ceiling.model_test_auc ?? "–")}
              hint="held-out games"
              tone="signal"
            />
            <Stat
              label="Share captured"
              value={percent(ceiling.share_of_available_signal_captured ?? 0, 0)}
              hint="of the gap from a coin flip to the ceiling"
            />
            <Stat
              label="Outcome noise"
              value={percent(ceiling.variance_share?.noise ?? 0, 0)}
              hint="of result variance is irreducible"
            />
          </div>

          <div className="grid grid--2" style={{ marginTop: 16 }}>
            <div>
              <div className="field__label" style={{ marginBottom: 6 }}>
                Ceiling by information source
              </div>
              <table className="table">
                <tbody>
                  {Object.entries(ceiling.ceilings_auc ?? {}).map(([name, value]) => (
                    <tr key={name}>
                      <td className="dim">{name.replace(/_/g, " ")}</td>
                      <td className="num">{value.toFixed(3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div>
              <div className="field__label" style={{ marginBottom: 6 }}>
                Share of outcome variance
              </div>
              <table className="table">
                <tbody>
                  {Object.entries(ceiling.variance_share ?? {}).map(([name, value]) => (
                    <tr key={name}>
                      <td className="dim">{name.replace(/_/g, " ")}</td>
                      <td className="num">{percent(value, 1)}</td>
                      <td style={{ width: 110 }}>
                        <div className="bar-track">
                          <div
                            className="bar-fill"
                            style={{ width: `${Math.round(value * 100)}%` }}
                          />
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {ceiling.note && <Callout>{ceiling.note}</Callout>}
        </Panel>
      )}
    </div>
  );
}
