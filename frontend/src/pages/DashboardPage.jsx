import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Calendar, Dumbbell, Trophy, Users } from 'lucide-react';
import { listTeamMatches } from '../api/matchesApi.js';
import { listTeamPlayers } from '../api/playersApi.js';
import { getTeamLeaderboard } from '../api/statsApi.js';
import { listTrainingSessions } from '../api/trainingApi.js';
import BarComparisonChart from '../components/charts/BarComparisonChart.jsx';
import MatchOutcomeStrip from '../components/charts/MatchOutcomeStrip.jsx';
import Badge from '../components/ui/Badge.jsx';
import Card from '../components/ui/Card.jsx';
import EmptyState from '../components/ui/EmptyState.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import StatCard from '../components/ui/StatCard.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import { formatDateTime } from '../utils/formatters.js';
import { canManageTeams } from '../utils/permissions.js';

export default function DashboardPage() {
  const { user } = useAuth();
  const { activeTeam, activeTeamId, loading: teamLoading, error: teamError } = useTeam();
  const [players, setPlayers] = useState([]);
  const [matches, setMatches] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [leaderboard, setLeaderboard] = useState(null);
  const [loading, setLoading] = useState(false);
  const [errors, setErrors] = useState({});

  const loadDashboard = useCallback(async () => {
    if (!activeTeamId) return;
    setLoading(true);
    const [playersRes, matchesRes, sessionsRes, leaderboardRes] = await Promise.allSettled([
      listTeamPlayers(activeTeamId),
      listTeamMatches(activeTeamId),
      listTrainingSessions(activeTeamId),
      getTeamLeaderboard(activeTeamId),
    ]);

    const nextErrors = {};
    if (playersRes.status === 'fulfilled') setPlayers(playersRes.value);
    else nextErrors.players = playersRes.reason;

    if (matchesRes.status === 'fulfilled') setMatches(matchesRes.value);
    else nextErrors.matches = matchesRes.reason;

    if (sessionsRes.status === 'fulfilled') setSessions(sessionsRes.value);
    else nextErrors.sessions = sessionsRes.reason;

    if (leaderboardRes.status === 'fulfilled') setLeaderboard(leaderboardRes.value);
    else nextErrors.leaderboard = leaderboardRes.reason;

    setErrors(nextErrors);
    setLoading(false);
  }, [activeTeamId]);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  if (teamLoading) return <LoadingSpinner label="Loading team workspace..." />;
  if (teamError) return <ErrorBanner error={teamError} pendingPhase="Phase 3" pendingFeature="Teams API" />;

  if (!activeTeam) {
    return (
      <EmptyState
        title="No Active Cricket Team"
        description={
          canManageTeams(user)
            ? 'Create your first cricket team to begin managing players, matches, and training.'
            : 'No cricket team is currently assigned to your account.'
        }
        action={
          canManageTeams(user) ? (
            <Link to="/teams" className="btn btn-primary">
              Create Team
            </Link>
          ) : null
        }
      />
    );
  }

  const upcomingMatches = matches.filter((m) => m.status === 'scheduled');
  const completedMatches = matches.filter((m) => m.status === 'completed');
  const wonCount = completedMatches.filter((m) => m.result === 'won').length;
  const lostCount = completedMatches.filter((m) => m.result === 'lost').length;
  const drawCount = completedMatches.filter((m) => m.result === 'draw' || m.result === 'no_result').length;

  const topBatters = (leaderboard?.batting || players)
    .slice()
    .sort((a, b) => (b.runs ?? b.career_summary?.runs ?? 0) - (a.runs ?? a.career_summary?.runs ?? 0))
    .slice(0, 5)
    .map((p) => ({
      id: p.player_id,
      label: p.full_name,
      value: p.runs ?? p.career_summary?.runs ?? 0,
    }));

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">{activeTeam.name}</h1>
          <p className="page-subtitle">
            {activeTeam.club_or_academy || 'Cricket Team'}
            {activeTeam.season ? ` • Season ${activeTeam.season}` : ''}
          </p>
        </div>
        <Badge variant="success">Cricket</Badge>
      </div>

      {loading && <LoadingSpinner label="Refreshing dashboard metrics..." />}

      <div className="grid-kpi">
        <StatCard label="Squad Players" value={players.length} meta="Active & bench roster" icon={Users} />
        <StatCard label="Upcoming Matches" value={upcomingMatches.length} meta="Scheduled fixtures" icon={Calendar} />
        <StatCard label="Matches Won" value={wonCount} meta={`${completedMatches.length} completed`} icon={Trophy} />
        <StatCard label="Training Sessions" value={sessions.length} meta="Team schedule" icon={Dumbbell} />
      </div>

      {Object.values(errors).length > 0 && (
        <ErrorBanner
          error={Object.values(errors)[0]}
          onRetry={loadDashboard}
          pendingPhase="Phases 3–4"
          pendingFeature="Dashboard data endpoints"
        />
      )}

      <div className="grid-dashboard-main">
        <Card title="Upcoming Matches & Recent Results" actions={<Link to="/matches">View All</Link>}>
          {matches.length === 0 ? (
            <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>No matches recorded for this team yet.</p>
          ) : (
            <div className="stack" style={{ gap: 'var(--space-3)' }}>
              {matches.slice(0, 5).map((match) => (
                <div
                  key={match.match_id}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 'var(--space-3)',
                    borderBottom: '1px solid var(--color-border)',
                    paddingBottom: 'var(--space-2)',
                  }}
                >
                  <div>
                    <Link to={`/matches/${match.match_id}`} style={{ fontWeight: 600 }}>
                      vs {match.opponent_name}
                    </Link>
                    <div style={{ fontSize: '0.825rem', color: 'var(--color-text-muted)' }}>
                      {match.format} • {match.venue} • {formatDateTime(match.match_date)}
                    </div>
                  </div>
                  <Badge variant={match.status === 'completed' ? 'success' : 'info'}>
                    {match.status === 'completed' ? match.result || 'completed' : match.status}
                  </Badge>
                </div>
              ))}
            </div>
          )}
        </Card>

        <div className="stack">
          <Card title="Match Outcomes">
            <MatchOutcomeStrip won={wonCount} lost={lostCount} draw={drawCount} />
          </Card>

          <Card title="Top Run Scorers" actions={<Link to="/statistics">Stats</Link>}>
            <BarComparisonChart items={topBatters} valueLabel="runs" />
          </Card>
        </div>
      </div>

      <Card title="Recent Training Sessions" actions={<Link to="/training">View Training</Link>}>
        {sessions.length === 0 ? (
          <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>No training sessions scheduled yet.</p>
        ) : (
          <div className="stack" style={{ gap: 'var(--space-2)' }}>
            {sessions.slice(0, 4).map((s) => (
              <div
                key={s.session_id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 'var(--space-3)',
                }}
              >
                <div>
                  <strong>{s.title}</strong>
                  <div style={{ fontSize: '0.825rem', color: 'var(--color-text-muted)' }}>
                    {s.location} • {formatDateTime(s.session_date)}
                  </div>
                </div>
                <Badge variant="neutral">{s.focus_area}</Badge>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
