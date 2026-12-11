/**
 * Application shell: navigation, the data-source banner, and page routing.
 *
 * Routing is a small piece of state rather than a router dependency. There are
 * five views and no deep links to support, and the bundle has to work offline.
 */

import { useEffect, useMemo, useState } from "react";

import { DataBanner, ErrorState, Loading } from "./components/ui";
import type { Meta } from "./lib/api";
import { api } from "./lib/api";
import { useAsync } from "./lib/useAsync";
import { DraftPage } from "./pages/DraftPage";
import { FearlessPage } from "./pages/FearlessPage";
import { RadarPage } from "./pages/RadarPage";
import { ReliabilityPage } from "./pages/ReliabilityPage";
import { TeamPage } from "./pages/TeamPage";

type View = "radar" | "team" | "fearless" | "draft" | "reliability";

const NAV: { view: View; label: string; hint: string }[] = [
  { view: "radar", label: "Drift radar", hint: "what moved in the league" },
  { view: "team", label: "Opponent", hint: "one team, in full" },
  { view: "fearless", label: "Fearless arc", hint: "how a series shifts" },
  { view: "draft", label: "Draft board", hint: "live pick and ban" },
  { view: "reliability", label: "Reliability", hint: "marking our own work" },
];

export default function App() {
  const meta = useAsync(() => api.meta(), []);
  const [view, setView] = useState<View>("radar");
  const [teamId, setTeamId] = useState<string | null>(null);
  const [metric, setMetric] = useState<string | undefined>();

  useEffect(() => {
    if (!teamId && meta.data) {
      setTeamId(meta.data.home_team_id ?? meta.data.teams[0]?.team_id ?? null);
    }
  }, [meta.data, teamId]);

  const openTeam = (nextTeam: string, nextMetric?: string) => {
    setTeamId(nextTeam);
    setMetric(nextMetric);
    setView("team");
  };

  return (
    <div className="shell">
      <Sidebar
        view={view}
        onSelect={(next) => {
          setView(next);
          if (next !== "team") setMetric(undefined);
        }}
        meta={meta.data}
      />

      <div className="main">
        <DataBanner provenance={meta.data?.provenance ?? null} />
        {meta.loading && <Loading what="the dataset" />}
        {meta.error && (
          <div className="page">
            <ErrorState error={meta.error} onRetry={meta.reload} />
          </div>
        )}
        {meta.data && (
          <Routed
            view={view}
            meta={meta.data}
            teamId={teamId}
            metric={metric}
            onOpenTeam={openTeam}
            onSelectTeam={(next) => {
              setTeamId(next);
              setMetric(undefined);
            }}
          />
        )}
      </div>
    </div>
  );
}

function Routed({
  view,
  meta,
  teamId,
  metric,
  onOpenTeam,
  onSelectTeam,
}: {
  view: View;
  meta: Meta;
  teamId: string | null;
  metric?: string;
  onOpenTeam: (teamId: string, metric?: string) => void;
  onSelectTeam: (teamId: string) => void;
}) {
  const resolved = teamId ?? meta.home_team_id ?? meta.teams[0]?.team_id ?? "";

  switch (view) {
    case "team":
      return (
        <TeamPage
          meta={meta}
          teamId={resolved}
          initialMetric={metric}
          onSelectTeam={onSelectTeam}
        />
      );
    case "fearless":
      return <FearlessPage meta={meta} teamId={resolved} onSelectTeam={onSelectTeam} />;
    case "draft":
      return <DraftPage meta={meta} />;
    case "reliability":
      return <ReliabilityPage />;
    case "radar":
    default:
      return <RadarPage meta={meta} onOpenTeam={onOpenTeam} />;
  }
}

function Sidebar({
  view,
  onSelect,
  meta,
}: {
  view: View;
  onSelect: (view: View) => void;
  meta: Meta | null;
}) {
  const supported = meta?.availability.available.length ?? 0;
  const withheld = useMemo(
    () => Object.keys(meta?.availability.withheld ?? {}).length,
    [meta],
  );

  return (
    <nav className="sidebar">
      <div className="brand">
        <Mark />
        <div>
          <div className="brand__name">Driftline</div>
          <div className="brand__tag">scout what changed</div>
        </div>
      </div>

      <div className="nav">
        <div className="nav__label">Scouting</div>
        {NAV.map((item) => (
          <button
            key={item.view}
            type="button"
            className={`nav__item${view === item.view ? " nav__item--active" : ""}`}
            onClick={() => onSelect(item.view)}
            title={item.hint}
          >
            <span className="nav__dot" />
            <span>{item.label}</span>
          </button>
        ))}
      </div>

      <div className="sidebar__foot">
        {meta && (
          <>
            <div>
              <span className="mono">{meta.teams.length}</span> teams ·{" "}
              <span className="mono">{supported}</span> metrics live
            </div>
            {withheld > 0 && (
              <div title="Metrics this dataset cannot support">
                <span className="mono">{withheld}</span> withheld for missing fields
              </div>
            )}
            <div>
              Change threshold{" "}
              <span className="mono">
                {Math.round(meta.settings.changepoint_threshold * 100)}%
              </span>
            </div>
          </>
        )}
        <div style={{ opacity: 0.7 }}>Local only. Loopback API.</div>
      </div>
    </nav>
  );
}

/** The mark: three regime levels with a boundary between the last two. */
function Mark() {
  return (
    <svg className="brand__mark" viewBox="0 0 32 32" aria-hidden="true">
      <rect x="0.5" y="0.5" width="31" height="31" rx="7" fill="#101822" stroke="#243040" />
      <line x1="6" y1="21" x2="14" y2="21" stroke="#5c6880" strokeWidth="2.2" strokeLinecap="round" />
      <line x1="14" y1="21" x2="14" y2="11" stroke="#32d3e8" strokeWidth="1.6" opacity="0.8" />
      <line x1="14" y1="11" x2="26" y2="11" stroke="#32d3e8" strokeWidth="2.6" strokeLinecap="round" />
      <circle cx="14" cy="11" r="2.2" fill="#32d3e8" />
    </svg>
  );
}
