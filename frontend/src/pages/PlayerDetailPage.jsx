import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getPlayer } from '../api/playersApi.js';
import { getPlayerStats } from '../api/statsApi.js';
import { getPlayerAttendance } from '../api/trainingApi.js';
import AttendanceRing from '../components/charts/AttendanceRing.jsx';
import Badge from '../components/ui/Badge.jsx';
import Card from '../components/ui/Card.jsx';
import DataTable from '../components/ui/DataTable.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import StatCard from '../components/ui/StatCard.jsx';
import {
  computeAttendanceRate,
  formatBattingAverage,
  formatDate,
  formatEconomy,
  formatStrikeRate,
} from '../utils/formatters.js';

export default function PlayerDetailPage() {
  const { playerId } = useParams();
  const [player, setPlayer] = useState(null);
  const [statsData, setStatsData] = useState(null);
  const [attendance, setAttendance] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadPlayerDetails = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const playerProfile = await getPlayer(playerId);
      setPlayer(playerProfile);

      const [statsRes, attRes] = await Promise.allSettled([
        getPlayerStats(playerId),
        getPlayerAttendance(playerId),
      ]);
      if (statsRes.status === 'fulfilled') setStatsData(statsRes.value);
      if (attRes.status === 'fulfilled') setAttendance(attRes.value);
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

  const summary = statsData?.career_summary || player.career_summary || {};
  const matchHistory = Array.isArray(statsData?.matches)
    ? statsData.matches
    : Array.isArray(statsData?.items)
      ? statsData.items
      : [];
  const attendanceRate = computeAttendanceRate(attendance);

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

      <div className="grid-kpi">
        <StatCard label="Matches" value={summary.matches ?? 0} />
        <StatCard
          label="Total Runs"
          value={summary.runs ?? 0}
          meta={`Avg ${formatBattingAverage(summary.runs, summary.matches, summary.not_outs)} • SR ${formatStrikeRate(summary.runs, summary.balls_faced)}`}
        />
        <StatCard
          label="Wickets"
          value={summary.wickets ?? 0}
          meta={`Econ ${formatEconomy(summary.runs_conceded, summary.overs_bowled)}`}
        />
        <StatCard label="Catches" value={summary.catches ?? 0} />
      </div>

      <div className="grid-2col">
        <Card title="Recent Match Performances">
          <DataTable
            columns={[
              { key: 'match_date', label: 'Date', render: (r) => formatDate(r.match_date) },
              { key: 'runs', label: 'Runs', numeric: true, render: (r) => r.batting?.runs ?? 0 },
              { key: 'balls', label: 'Balls', numeric: true, render: (r) => r.batting?.balls ?? 0 },
              { key: 'wickets', label: 'Wkts', numeric: true, render: (r) => r.bowling?.wickets ?? 0 },
              { key: 'overs', label: 'Overs', numeric: true, render: (r) => r.bowling?.overs ?? 0 },
            ]}
            rows={matchHistory}
            keyField="match_id"
            emptyMessage="No match stats recorded for this player yet."
          />
        </Card>

        <Card title="Training Attendance">
          <div className="stack">
            <AttendanceRing percentage={attendanceRate} label="Attendance Rate" />
            <DataTable
              columns={[
                { key: 'session_date', label: 'Date', render: (r) => formatDate(r.session_date) },
                { key: 'status', label: 'Status', render: (r) => <Badge>{r.status}</Badge> },
              ]}
              rows={attendance}
              keyField="session_id"
              emptyMessage="No attendance records yet."
            />
          </div>
        </Card>
      </div>
    </div>
  );
}
