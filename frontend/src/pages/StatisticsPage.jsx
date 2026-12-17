import { useCallback, useEffect, useState } from 'react';
import { listTeamPlayers } from '../api/playersApi.js';
import { getTeamAnalytics, getTeamLeaderboard } from '../api/statsApi.js';
import BarComparisonChart from '../components/charts/BarComparisonChart.jsx';
import PlayerComparisonCard from '../components/stats/PlayerComparisonCard.jsx';
import Card from '../components/ui/Card.jsx';
import DataTable from '../components/ui/DataTable.jsx';
import EmptyState from '../components/ui/EmptyState.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import StatCard from '../components/ui/StatCard.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import { formatMetric } from '../utils/formatters.js';
import { canTriggerAiAnalysis } from '../utils/permissions.js';

export default function StatisticsPage() {
  const { user } = useAuth();
  const { activeTeamId, activeTeam } = useTeam();
  const [formatFilter, setFormatFilter] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [leaderboard, setLeaderboard] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [players, setPlayers] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const canCompare = canTriggerAiAnalysis(user);

  const loadLeaderboard = useCallback(async () => {
    if (!activeTeamId) return;
    setLoading(true);
    setError(null);
    const params = {};
    if (formatFilter) params.format = formatFilter;
    if (startDate) params.start_date = `${startDate}T00:00:00Z`;
    if (endDate) params.end_date = `${endDate}T23:59:59Z`;

    try {
      const [lb, an, pl] = await Promise.all([
        getTeamLeaderboard(activeTeamId, params),
        getTeamAnalytics(activeTeamId, params).catch(() => null),
        canCompare ? listTeamPlayers(activeTeamId).catch(() => []) : Promise.resolve([]),
      ]);
      setLeaderboard(lb);
      setAnalytics(an);
      setPlayers(pl);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [activeTeamId, formatFilter, startDate, endDate, canCompare]);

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
          <p className="page-subtitle">{activeTeam?.name} batting, bowling, and team performance</p>
        </div>
      </div>

      <div className="card">
        <div className="row-wrap">
          <select
            className="form-select"
            style={{ width: 'auto', minWidth: '150px' }}
            value={formatFilter}
            onChange={(e) => setFormatFilter(e.target.value)}
            aria-label="Filter statistics by match format"
          >
            <option value="">All Formats</option>
            <option value="T10">T10</option>
            <option value="T20">T20</option>
            <option value="ODI">ODI</option>
            <option value="Custom">Custom</option>
          </select>

          <input
            type="date"
            className="form-input"
            style={{ width: 'auto' }}
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            aria-label="Statistics start date"
          />

          <input
            type="date"
            className="form-input"
            style={{ width: 'auto' }}
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            aria-label="Statistics end date"
          />
        </div>
      </div>

      {analytics && (
        <div className="grid-kpi">
          <StatCard label="Completed Matches" value={analytics.matches_played} />
          <StatCard label="Won / Lost" value={`${analytics.matches_won} / ${analytics.matches_lost}`} />
          <StatCard label="Win Rate" value={formatMetric(analytics.win_percentage, '%')} />
          <StatCard
            label="Attendance Rate"
            value={formatMetric(analytics.training_attendance_summary?.attendance_percentage, '%')}
          />
        </div>
      )}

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
                { key: 'innings_played', label: 'Innings', numeric: true },
                { key: 'runs', label: 'Runs', numeric: true },
                { key: 'highest_score', label: 'HS', numeric: true },
                { key: 'average', label: 'Avg', numeric: true, render: (r) => formatMetric(r.average) },
                { key: 'strike_rate', label: 'SR', numeric: true, render: (r) => formatMetric(r.strike_rate) },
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
                { key: 'economy', label: 'Economy', numeric: true, render: (r) => formatMetric(r.economy) },
                { key: 'best_bowling', label: 'Best', numeric: true, render: (r) => r.best_bowling || 'N/A' },
              ]}
              rows={bowling}
              keyField="player_id"
              emptyMessage="No bowling statistics recorded yet."
            />
          </Card>

          {canCompare && (
            <PlayerComparisonCard
              teamId={activeTeamId}
              players={players}
              matchFormat={formatFilter}
            />
          )}
        </>
      )}
    </div>
  );
}
