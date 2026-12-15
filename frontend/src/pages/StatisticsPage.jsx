import { useCallback, useEffect, useState } from 'react';
import { getTeamLeaderboard } from '../api/statsApi.js';
import BarComparisonChart from '../components/charts/BarComparisonChart.jsx';
import Card from '../components/ui/Card.jsx';
import DataTable from '../components/ui/DataTable.jsx';
import EmptyState from '../components/ui/EmptyState.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import { useTeam } from '../hooks/useTeam.js';
import { formatBattingAverage, formatEconomy, formatStrikeRate } from '../utils/formatters.js';

export default function StatisticsPage() {
  const { activeTeamId, activeTeam } = useTeam();
  const [leaderboard, setLeaderboard] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const loadLeaderboard = useCallback(async () => {
    if (!activeTeamId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await getTeamLeaderboard(activeTeamId);
      setLeaderboard(data);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [activeTeamId]);

  useEffect(() => {
    loadLeaderboard();
  }, [loadLeaderboard]);

  if (!activeTeamId) {
    return <EmptyState title="Select a Team" description="Choose or create a cricket team to view statistics." />;
  }

  const batting = Array.isArray(leaderboard?.batting) ? leaderboard.batting : [];
  const bowling = Array.isArray(leaderboard?.bowling) ? leaderboard.bowling : [];

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Cricket Statistics</h1>
          <p className="page-subtitle">{activeTeam?.name} batting and bowling leaderboards</p>
        </div>
      </div>

      {loading || (!leaderboard && !error) ? (
        <LoadingSpinner label="Loading team leaderboards..." />
      ) : error ? (
        <ErrorBanner error={error} onRetry={loadLeaderboard} pendingPhase="Phase 4" pendingFeature="Team statistics" />
      ) : (
        <>
          <div className="grid-2col">
            <Card title="Top Run Scorers">
              <BarComparisonChart
                items={batting.slice(0, 5).map((p) => ({
                  id: p.player_id,
                  label: p.full_name,
                  value: p.runs ?? 0,
                }))}
                valueLabel="runs"
              />
            </Card>

            <Card title="Top Wicket Takers">
              <BarComparisonChart
                items={bowling.slice(0, 5).map((p) => ({
                  id: p.player_id,
                  label: p.full_name,
                  value: p.wickets ?? 0,
                }))}
                valueLabel="wkts"
                color="var(--color-accent)"
              />
            </Card>
          </div>

          <Card title="Batting Leaderboard">
            <DataTable
              columns={[
                { key: 'full_name', label: 'Player' },
                { key: 'matches', label: 'Matches', numeric: true },
                { key: 'runs', label: 'Runs', numeric: true },
                { key: 'average', label: 'Avg', numeric: true, render: (r) => formatBattingAverage(r.runs, r.matches, r.not_outs) },
                { key: 'strike_rate', label: 'SR', numeric: true, render: (r) => formatStrikeRate(r.runs, r.balls_faced) },
              ]}
              rows={batting}
              keyField="player_id"
              emptyMessage="No batting statistics recorded yet."
            />
          </Card>

          <Card title="Bowling Leaderboard">
            <DataTable
              columns={[
                { key: 'full_name', label: 'Player' },
                { key: 'matches', label: 'Matches', numeric: true },
                { key: 'overs_bowled', label: 'Overs', numeric: true },
                { key: 'wickets', label: 'Wickets', numeric: true },
                { key: 'economy', label: 'Economy', numeric: true, render: (r) => formatEconomy(r.runs_conceded, r.overs_bowled) },
              ]}
              rows={bowling}
              keyField="player_id"
              emptyMessage="No bowling statistics recorded yet."
            />
          </Card>
        </>
      )}
    </div>
  );
}
