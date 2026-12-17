import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getPlayer } from '../api/playersApi.js';
import { getPlayerProgress, getPlayerStats } from '../api/statsApi.js';
import { getPlayerAttendance } from '../api/trainingApi.js';
import AttendanceRing from '../components/charts/AttendanceRing.jsx';
import Badge from '../components/ui/Badge.jsx';
import Card from '../components/ui/Card.jsx';
import DataTable from '../components/ui/DataTable.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import StatCard from '../components/ui/StatCard.jsx';
import { formatDate, formatMetric } from '../utils/formatters.js';

export default function PlayerDetailPage() {
  const { playerId } = useParams();
  const [player, setPlayer] = useState(null);
  const [statsData, setStatsData] = useState(null);
  const [statsError, setStatsError] = useState(null);
  const [attendanceData, setAttendanceData] = useState(null);
  const [attendanceError, setAttendanceError] = useState(null);
  const [progressData, setProgressData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadPlayerDetails = useCallback(async () => {
    setLoading(true);
    setError(null);
    setStatsError(null);
    setAttendanceError(null);
    try {
      const playerProfile = await getPlayer(playerId);
      setPlayer(playerProfile);

      const [statsRes, attRes, progRes] = await Promise.allSettled([
        getPlayerStats(playerId),
        getPlayerAttendance(playerId),
        getPlayerProgress(playerId),
      ]);
      if (statsRes.status === 'fulfilled') setStatsData(statsRes.value);
      else setStatsError(statsRes.reason);

      if (attRes.status === 'fulfilled') setAttendanceData(attRes.value);
      else setAttendanceError(attRes.reason);

      if (progRes.status === 'fulfilled') setProgressData(progRes.value);
      else setProgressData(null);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [playerId]);

  useEffect(() => {
    loadPlayerDetails();
  }, [loadPlayerDetails]);

  if (loading) return <LoadingSpinner label="Loading player profile..." />;
  if (error) {
    return (
      <div className="stack">
        <ErrorBanner error={error} onRetry={loadPlayerDetails} pendingPhase="Phase 3" pendingFeature="Player profile" />
        <Link to="/players">Back to Players</Link>
      </div>
    );
  }
  if (!player) return null;

  const batting = statsData?.batting || {};
  const bowling = statsData?.bowling || {};
  const fielding = statsData?.fielding || {};
  const recentPerformances = statsData?.recent_performances || [];
  const attendanceRecords = attendanceData?.records || [];
  const attendancePct = attendanceData?.summary?.attendance_percentage ?? 0;

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">
            {player.full_name} {player.jersey_number != null ? `#${player.jersey_number}` : ''}
          </h1>
          <p className="page-subtitle">
            {player.playing_role} • {player.batting_style || 'N/A'} • {player.bowling_style || 'N/A'}
          </p>
        </div>
        <div className="row-wrap">
          <Badge variant={player.status === 'active' ? 'success' : 'warning'}>{player.status}</Badge>
          <Link to="/ai-coach" className="btn btn-primary btn-sm">
            View AI Recommendations
          </Link>
        </div>
      </div>

      {statsError && <ErrorBanner error={statsError} pendingPhase="Phase 4" pendingFeature="Player statistics" />}

      <div className="grid-kpi">
        <StatCard label="Matches Played" value={statsData?.matches_played ?? 0} />
        <StatCard
          label="Total Runs"
          value={batting.total_runs ?? 0}
          meta={`Avg ${formatMetric(batting.batting_average)} • SR ${formatMetric(batting.strike_rate)}`}
        />
        <StatCard
          label="Wickets"
          value={bowling.total_wickets ?? 0}
          meta={`Econ ${formatMetric(bowling.economy_rate)} • Best ${bowling.best_bowling || 'N/A'}`}
        />
        <StatCard
          label="Fielding"
          value={fielding.total_dismissals ?? 0}
          meta={`${fielding.catches ?? 0} catches • ${fielding.run_outs ?? 0} run outs`}
        />
      </div>

      <div className="grid-2col">
        <Card title="Recent Match Performances">
          <DataTable
            columns={[
              { key: 'start_time', label: 'Date', render: (r) => formatDate(r.start_time) },
              { key: 'opponent_name', label: 'Opponent' },
              { key: 'format', label: 'Format' },
              { key: 'runs_scored', label: 'Runs', numeric: true },
              { key: 'balls_faced', label: 'Balls', numeric: true },
              { key: 'wickets_taken', label: 'Wkts', numeric: true },
              { key: 'overs_bowled', label: 'Overs', numeric: true },
            ]}
            rows={recentPerformances}
            keyField="match_id"
            emptyMessage="No completed match stats recorded for this player yet."
          />
        </Card>

        <Card title="Training Attendance">
          {attendanceError ? (
            <ErrorBanner error={attendanceError} pendingPhase="Phase 4" pendingFeature="Player attendance" />
          ) : (
            <div className="stack">
              <AttendanceRing
                percentage={attendancePct ?? 0}
                label={
                  attendanceData?.summary?.attendance_percentage == null
                    ? 'Attendance Rate (No eligible sessions)'
                    : 'Attendance Rate'
                }
              />
              <DataTable
                columns={[
                  { key: 'start_time', label: 'Date', render: (r) => formatDate(r.start_time) },
                  { key: 'title', label: 'Session' },
                  { key: 'status', label: 'Status', render: (r) => <Badge>{r.status}</Badge> },
                ]}
                rows={attendanceRecords}
                keyField="session_id"
                emptyMessage="No attendance records yet."
              />
            </div>
          )}
        </Card>
      </div>

      {progressData && (
        <Card
          title="Performance Progression & Training Plans"
          actions={
            <Badge variant={progressData.insufficient_data ? 'warning' : 'info'}>
              Active/Completed Plans: {progressData.active_or_completed_plans_count ?? 0}
            </Badge>
          }
        >
          <div className="stack" style={{ fontSize: '0.9rem' }}>
            {Array.isArray(progressData.observations) && progressData.observations.length > 0 && (
              <ul style={{ margin: '0 0 0 18px' }}>
                {progressData.observations.map((obs, idx) => (
                  <li key={idx}>{obs}</li>
                ))}
              </ul>
            )}

            {Array.isArray(progressData.recent_vs_baseline_deltas) &&
              progressData.recent_vs_baseline_deltas.length > 0 && (
                <div>
                  <strong>Recent vs Baseline Window:</strong>
                  <ul style={{ margin: '4px 0 0 18px' }}>
                    {progressData.recent_vs_baseline_deltas.map((d) => (
                      <li key={d.metric_name}>
                        <strong>{d.metric_name}:</strong> {d.note} ({d.direction})
                      </li>
                    ))}
                  </ul>
                </div>
              )}

            {Array.isArray(progressData.disclaimers) && progressData.disclaimers.length > 0 && (
              <div className="muted" style={{ fontSize: '0.8rem' }}>
                {progressData.disclaimers.join(' ')}
              </div>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
