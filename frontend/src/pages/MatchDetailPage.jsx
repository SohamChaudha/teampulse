import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getMatch } from '../api/matchesApi.js';
import { listTeamPlayers } from '../api/playersApi.js';
import { getMatchStats, upsertPlayerMatchStats } from '../api/statsApi.js';
import Badge from '../components/ui/Badge.jsx';
import Button from '../components/ui/Button.jsx';
import Card from '../components/ui/Card.jsx';
import DataTable from '../components/ui/DataTable.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import FormField from '../components/ui/FormField.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import Modal from '../components/ui/Modal.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import { formatDateTime, formatEconomy, formatStrikeRate } from '../utils/formatters.js';
import { canRecordMatchStats } from '../utils/permissions.js';

const EMPTY_STATS = {
  player_id: '',
  runs: 0,
  balls: 0,
  fours: 0,
  sixes: 0,
  not_out: false,
  dismissal: '',
  overs: 0,
  maidens: 0,
  runs_conceded: 0,
  wickets: 0,
  catches: 0,
};

export default function MatchDetailPage() {
  const { matchId } = useParams();
  const { user } = useAuth();
  const { activeTeamId } = useTeam();
  const [match, setMatch] = useState(null);
  const [scorecard, setScorecard] = useState([]);
  const [players, setPlayers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [statsModalOpen, setStatsModalOpen] = useState(false);
  const [statsForm, setStatsForm] = useState(EMPTY_STATS);
  const [saveError, setSaveError] = useState(null);
  const [saving, setSaving] = useState(false);

  const allowStatsEdit = canRecordMatchStats(user);

  const loadMatchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const matchData = await getMatch(matchId);
      setMatch(matchData);

      const teamIdForPlayers = matchData?.team_id || activeTeamId;
      const [statsRes, playersRes] = await Promise.allSettled([
        getMatchStats(matchId),
        teamIdForPlayers ? listTeamPlayers(teamIdForPlayers) : Promise.resolve([]),
      ]);
      if (statsRes.status === 'fulfilled') setScorecard(statsRes.value);
      if (playersRes.status === 'fulfilled') setPlayers(playersRes.value);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [matchId, activeTeamId]);

  useEffect(() => {
    loadMatchData();
  }, [loadMatchData]);

  const handleSaveStats = async (e) => {
    e.preventDefault();
    if (!statsForm.player_id) return;
    setSaving(true);
    setSaveError(null);
    try {
      await upsertPlayerMatchStats(matchId, statsForm.player_id, {
        batting: {
          runs: Number(statsForm.runs) || 0,
          balls: Number(statsForm.balls) || 0,
          fours: Number(statsForm.fours) || 0,
          sixes: Number(statsForm.sixes) || 0,
          not_out: Boolean(statsForm.not_out),
          dismissal: statsForm.dismissal.trim() || null,
        },
        bowling: {
          overs: Number(statsForm.overs) || 0,
          maidens: Number(statsForm.maidens) || 0,
          runs_conceded: Number(statsForm.runs_conceded) || 0,
          wickets: Number(statsForm.wickets) || 0,
          wides: 0,
          no_balls: 0,
        },
        fielding: {
          catches: Number(statsForm.catches) || 0,
          run_outs: 0,
          stumpings: 0,
        },
      });
      setStatsModalOpen(false);
      await loadMatchData();
    } catch (err) {
      setSaveError(err);
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <LoadingSpinner label="Loading match details..." />;
  if (error) {
    return (
      <div className="stack">
        <ErrorBanner error={error} onRetry={loadMatchData} pendingPhase="Phase 4" pendingFeature="Match details" />
        <Link to="/matches">Back to Matches</Link>
      </div>
    );
  }
  if (!match) return null;

  const playerMap = Object.fromEntries(players.map((p) => [p.player_id, p.full_name]));

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">vs {match.opponent_name}</h1>
          <p className="page-subtitle">
            {match.format} • {match.venue} • {formatDateTime(match.match_date)}
          </p>
        </div>
        <div className="row-wrap">
          <Badge variant={match.status === 'completed' ? 'success' : 'info'}>{match.status}</Badge>
          {allowStatsEdit && (
            <Button
              onClick={() => {
                setStatsForm({ ...EMPTY_STATS, player_id: players[0]?.player_id || '' });
                setSaveError(null);
                setStatsModalOpen(true);
              }}
            >
              Record Player Stats
            </Button>
          )}
        </div>
      </div>

      {match.status === 'completed' && (
        <Card title="Match Result Summary">
          <p style={{ margin: 0 }}>
            <strong>Result:</strong> {match.result || 'Recorded'} • <strong>Team Score:</strong>{' '}
            {match.team_score || 'N/A'} • <strong>Opponent Score:</strong> {match.opponent_score || 'N/A'}
          </p>
          {match.notes && <p style={{ margin: 'var(--space-2) 0 0', color: 'var(--color-text-muted)' }}>{match.notes}</p>}
        </Card>
      )}

      <Card title="Player Match Scorecard">
        <DataTable
          columns={[
            { key: 'player_id', label: 'Player', render: (r) => r.player_name || playerMap[r.player_id] || r.player_id },
            { key: 'runs', label: 'Runs', numeric: true, render: (r) => r.batting?.runs ?? 0 },
            { key: 'balls', label: 'Balls', numeric: true, render: (r) => r.batting?.balls ?? 0 },
            { key: 'sr', label: 'SR', numeric: true, render: (r) => formatStrikeRate(r.batting?.runs, r.batting?.balls) },
            { key: 'overs', label: 'Overs', numeric: true, render: (r) => r.bowling?.overs ?? 0 },
            { key: 'wickets', label: 'Wkts', numeric: true, render: (r) => r.bowling?.wickets ?? 0 },
            { key: 'econ', label: 'Econ', numeric: true, render: (r) => formatEconomy(r.bowling?.runs_conceded, r.bowling?.overs) },
            { key: 'catches', label: 'Catches', numeric: true, render: (r) => r.fielding?.catches ?? 0 },
          ]}
          rows={scorecard}
          keyField="player_id"
          emptyMessage="No scorecard stats recorded for this match yet."
        />
      </Card>

      <Modal isOpen={statsModalOpen} title="Record / Update Player Match Stats" onClose={() => setStatsModalOpen(false)}>
        <form onSubmit={handleSaveStats}>
          {saveError && (
            <div style={{ marginBottom: 'var(--space-4)' }}>
              <ErrorBanner error={saveError} pendingPhase="Phase 4" pendingFeature="Match stats entry" />
            </div>
          )}

          <FormField label="Player" htmlFor="stats-player">
            <select
              id="stats-player"
              className="form-select"
              value={statsForm.player_id}
              onChange={(e) => setStatsForm((prev) => ({ ...prev, player_id: e.target.value }))}
              required
            >
              <option value="">Select squad player</option>
              {players.map((p) => (
                <option key={p.player_id} value={p.player_id}>
                  {p.full_name}
                </option>
              ))}
            </select>
          </FormField>

          <div className="grid-2col">
            <FormField label="Runs Scored" htmlFor="stats-runs">
              <input
                id="stats-runs"
                type="number"
                min="0"
                className="form-input"
                value={statsForm.runs}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, runs: e.target.value }))}
              />
            </FormField>
            <FormField label="Balls Faced" htmlFor="stats-balls">
              <input
                id="stats-balls"
                type="number"
                min="0"
                className="form-input"
                value={statsForm.balls}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, balls: e.target.value }))}
              />
            </FormField>
            <FormField label="Overs Bowled" htmlFor="stats-overs">
              <input
                id="stats-overs"
                type="number"
                step="0.1"
                min="0"
                className="form-input"
                value={statsForm.overs}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, overs: e.target.value }))}
              />
            </FormField>
            <FormField label="Wickets Taken" htmlFor="stats-wickets">
              <input
                id="stats-wickets"
                type="number"
                min="0"
                className="form-input"
                value={statsForm.wickets}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, wickets: e.target.value }))}
              />
            </FormField>
            <FormField label="Runs Conceded" htmlFor="stats-conceded">
              <input
                id="stats-conceded"
                type="number"
                min="0"
                className="form-input"
                value={statsForm.runs_conceded}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, runs_conceded: e.target.value }))}
              />
            </FormField>
            <FormField label="Catches" htmlFor="stats-catches">
              <input
                id="stats-catches"
                type="number"
                min="0"
                className="form-input"
                value={statsForm.catches}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, catches: e.target.value }))}
              />
            </FormField>
          </div>

          <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
            <Button variant="secondary" onClick={() => setStatsModalOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" disabled={!statsForm.player_id || saving}>
              {saving ? 'Saving...' : 'Save Stats'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
