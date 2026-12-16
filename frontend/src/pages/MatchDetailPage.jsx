import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getMatch, getMatchSquad, updateMatchSquad } from '../api/matchesApi.js';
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
import { formatDateTime, formatMetric, oversToBalls } from '../utils/formatters.js';
import { canManageMatches, canRecordMatchStats } from '../utils/permissions.js';

const EMPTY_STATS = {
  player_id: '',
  batting_status: 'batted',
  runs_scored: 0,
  balls_faced: 0,
  fours: 0,
  sixes: 0,
  dismissal_status: 'not_out',
  bowling_status: 'did_not_bowl',
  overs: '0',
  maidens: 0,
  runs_conceded: 0,
  wickets_taken: 0,
  catches: 0,
  run_outs: 0,
  stumpings: 0,
};

export default function MatchDetailPage() {
  const { matchId } = useParams();
  const { user } = useAuth();
  const { activeTeamId } = useTeam();
  const [match, setMatch] = useState(null);
  const [squad, setSquad] = useState([]);
  const [scorecard, setScorecard] = useState([]);
  const [players, setPlayers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [squadModalOpen, setSquadModalOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState([]);
  const [squadError, setSquadError] = useState(null);
  const [savingSquad, setSavingSquad] = useState(false);

  const [statsModalOpen, setStatsModalOpen] = useState(false);
  const [statsForm, setStatsForm] = useState(EMPTY_STATS);
  const [saveError, setSaveError] = useState(null);
  const [saving, setSaving] = useState(false);

  const allowManage = canManageMatches(user);
  const allowStatsEdit = canRecordMatchStats(user);

  const loadMatchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const matchData = await getMatch(matchId);
      setMatch(matchData);

      const teamIdForPlayers = matchData?.team_id || activeTeamId;
      const [squadRes, statsRes, playersRes] = await Promise.allSettled([
        getMatchSquad(matchId),
        getMatchStats(matchId),
        teamIdForPlayers ? listTeamPlayers(teamIdForPlayers) : Promise.resolve([]),
      ]);
      if (squadRes.status === 'fulfilled') setSquad(squadRes.value);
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

  const handleSaveSquad = async (e) => {
    e.preventDefault();
    if (!selectedIds.length) return;
    setSavingSquad(true);
    setSquadError(null);
    try {
      await updateMatchSquad(matchId, {
        members: selectedIds.map((player_id) => ({ player_id, is_playing_xi: true })),
      });
      setSquadModalOpen(false);
      await loadMatchData();
    } catch (err) {
      setSquadError(err);
    } finally {
      setSavingSquad(false);
    }
  };

  const handleSaveStats = async (e) => {
    e.preventDefault();
    if (!statsForm.player_id) return;
    setSaving(true);
    setSaveError(null);
    try {
      const batted = statsForm.batting_status === 'batted';
      const bowled = statsForm.bowling_status === 'bowled';
      await upsertPlayerMatchStats(matchId, statsForm.player_id, {
        innings_number: 1,
        batting_status: statsForm.batting_status,
        runs_scored: batted ? Number(statsForm.runs_scored) || 0 : 0,
        balls_faced: batted ? Number(statsForm.balls_faced) || 0 : 0,
        fours: batted ? Number(statsForm.fours) || 0 : 0,
        sixes: batted ? Number(statsForm.sixes) || 0 : 0,
        dismissal_status: batted ? statsForm.dismissal_status : null,
        bowling_status: statsForm.bowling_status,
        legal_deliveries: bowled ? oversToBalls(statsForm.overs) : 0,
        runs_conceded: bowled ? Number(statsForm.runs_conceded) || 0 : 0,
        wickets_taken: bowled ? Number(statsForm.wickets_taken) || 0 : 0,
        maidens: bowled ? Number(statsForm.maidens) || 0 : 0,
        catches: Number(statsForm.catches) || 0,
        run_outs: Number(statsForm.run_outs) || 0,
        stumpings: Number(statsForm.stumpings) || 0,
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
  const eligibleStatsPlayers = squad.length
    ? squad.map((s) => ({ player_id: s.player_id, full_name: s.full_name || playerMap[s.player_id] || s.player_id }))
    : players;
  const canEditStatsNow =
    allowStatsEdit && match.format !== 'Test' && ['in_progress', 'completed'].includes(match.status);
  const canEditSquadNow = allowManage && !['completed', 'cancelled'].includes(match.status);

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">vs {match.opponent_name}</h1>
          <p className="page-subtitle">
            {match.format} • {match.venue} • {formatDateTime(match.start_time)}
          </p>
        </div>
        <div className="row-wrap">
          <Badge variant={match.status === 'completed' ? 'success' : 'info'}>{match.status}</Badge>
          {canEditSquadNow && (
            <Button
              variant="secondary"
              onClick={() => {
                setSelectedIds(squad.map((s) => s.player_id));
                setSquadError(null);
                setSquadModalOpen(true);
              }}
            >
              Manage Squad
            </Button>
          )}
          {allowStatsEdit && (
            <Button
              disabled={!canEditStatsNow}
              title={
                match.format === 'Test'
                  ? 'Test multi-innings scoring is restricted in Phase 4'
                  : !['in_progress', 'completed'].includes(match.status)
                    ? 'Move match to In Progress or Completed before recording stats'
                    : ''
              }
              onClick={() => {
                setStatsForm({ ...EMPTY_STATS, player_id: eligibleStatsPlayers[0]?.player_id || '' });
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
            <strong>Result:</strong> {match.result_type || 'Recorded'}
            {match.winning_margin ? ` (${match.winning_margin})` : ''}
            {match.team_score != null ? ` • Team: ${match.team_score}/${match.team_wickets ?? '-'}` : ''}
            {match.opponent_score != null ? ` vs Opponent: ${match.opponent_score}/${match.opponent_wickets ?? '-'}` : ''}
          </p>
          {match.notes && <p style={{ margin: 'var(--space-2) 0 0', color: 'var(--color-text-muted)' }}>{match.notes}</p>}
        </Card>
      )}

      <Card title="Selected Playing Squad">
        <DataTable
          columns={[
            { key: 'full_name', label: 'Player', render: (r) => r.full_name || playerMap[r.player_id] || r.player_id },
            { key: 'playing_role', label: 'Role', render: (r) => r.playing_role || '—' },
            { key: 'is_playing_xi', label: 'XI', render: (r) => (r.is_playing_xi ? 'Playing XI' : 'Bench') },
          ]}
          rows={squad}
          keyField="player_id"
          emptyMessage="No match squad selected yet."
        />
      </Card>

      <Card title="Player Match Scorecard">
        <DataTable
          columns={[
            { key: 'player_id', label: 'Player', render: (r) => r.player_name || playerMap[r.player_id] || r.player_id },
            { key: 'batting_status', label: 'Bat' },
            { key: 'runs_scored', label: 'Runs', numeric: true },
            { key: 'balls_faced', label: 'Balls', numeric: true },
            { key: 'strike_rate', label: 'SR', numeric: true, render: (r) => formatMetric(r.strike_rate) },
            { key: 'overs_bowled', label: 'Overs', numeric: true },
            { key: 'wickets_taken', label: 'Wkts', numeric: true },
            { key: 'economy_rate', label: 'Econ', numeric: true, render: (r) => formatMetric(r.economy_rate) },
            { key: 'catches', label: 'Catches', numeric: true },
          ]}
          rows={scorecard}
          keyField="player_id"
          emptyMessage="No scorecard stats recorded for this match yet."
        />
      </Card>

      <Modal isOpen={squadModalOpen} title="Select Match Squad" onClose={() => setSquadModalOpen(false)}>
        <form onSubmit={handleSaveSquad} className="stack">
          {squadError && <ErrorBanner error={squadError} pendingPhase="Phase 4" pendingFeature="Squad selection" />}
          <div className="stack" style={{ gap: '8px', maxHeight: '260px', overflowY: 'auto' }}>
            {players.map((p) => {
              const checked = selectedIds.includes(p.player_id);
              return (
                <label key={p.player_id} className="row-wrap" style={{ justifyContent: 'space-between' }}>
                  <span>
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={p.status !== 'active'}
                      onChange={(e) => {
                        setSelectedIds((prev) =>
                          e.target.checked ? [...prev, p.player_id] : prev.filter((id) => id !== p.player_id),
                        );
                      }}
                    />{' '}
                    {p.full_name} ({p.playing_role})
                  </span>
                  <Badge variant={p.status === 'active' ? 'success' : 'warning'}>{p.status}</Badge>
                </label>
              );
            })}
          </div>
          <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
            <Button variant="secondary" onClick={() => setSquadModalOpen(false)} disabled={savingSquad}>
              Cancel
            </Button>
            <Button type="submit" disabled={!selectedIds.length || savingSquad}>
              {savingSquad ? 'Saving...' : 'Save Squad'}
            </Button>
          </div>
        </form>
      </Modal>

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
              {eligibleStatsPlayers.map((p) => (
                <option key={p.player_id} value={p.player_id}>
                  {p.full_name}
                </option>
              ))}
            </select>
          </FormField>

          <div className="grid-2col">
            <FormField label="Batting Participation" htmlFor="stats-bat-status">
              <select
                id="stats-bat-status"
                className="form-select"
                value={statsForm.batting_status}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, batting_status: e.target.value }))}
              >
                <option value="batted">Batted</option>
                <option value="not_batted">Did Not Bat (Not Batted)</option>
                <option value="dnb">DNB</option>
                <option value="absent_hurt">Absent Hurt</option>
              </select>
            </FormField>

            {statsForm.batting_status === 'batted' && (
              <FormField label="Dismissal" htmlFor="stats-dismissal">
                <select
                  id="stats-dismissal"
                  className="form-select"
                  value={statsForm.dismissal_status}
                  onChange={(e) => setStatsForm((prev) => ({ ...prev, dismissal_status: e.target.value }))}
                >
                  <option value="not_out">Not Out</option>
                  <option value="caught">Caught</option>
                  <option value="bowled">Bowled</option>
                  <option value="lbw">LBW</option>
                  <option value="run_out">Run Out</option>
                  <option value="stumped">Stumped</option>
                  <option value="hit_wicket">Hit Wicket</option>
                  <option value="retired_hurt">Retired Hurt</option>
                </select>
              </FormField>
            )}
          </div>

          {statsForm.batting_status === 'batted' && (
            <div className="grid-2col">
              <FormField label="Runs Scored" htmlFor="stats-runs">
                <input
                  id="stats-runs"
                  type="number"
                  min="0"
                  className="form-input"
                  value={statsForm.runs_scored}
                  onChange={(e) => setStatsForm((prev) => ({ ...prev, runs_scored: e.target.value }))}
                />
              </FormField>
              <FormField label="Balls Faced" htmlFor="stats-balls">
                <input
                  id="stats-balls"
                  type="number"
                  min="0"
                  className="form-input"
                  value={statsForm.balls_faced}
                  onChange={(e) => setStatsForm((prev) => ({ ...prev, balls_faced: e.target.value }))}
                />
              </FormField>
              <FormField label="Fours" htmlFor="stats-fours">
                <input
                  id="stats-fours"
                  type="number"
                  min="0"
                  className="form-input"
                  value={statsForm.fours}
                  onChange={(e) => setStatsForm((prev) => ({ ...prev, fours: e.target.value }))}
                />
              </FormField>
              <FormField label="Sixes" htmlFor="stats-sixes">
                <input
                  id="stats-sixes"
                  type="number"
                  min="0"
                  className="form-input"
                  value={statsForm.sixes}
                  onChange={(e) => setStatsForm((prev) => ({ ...prev, sixes: e.target.value }))}
                />
              </FormField>
            </div>
          )}

          <FormField label="Bowling Participation" htmlFor="stats-bowl-status">
            <select
              id="stats-bowl-status"
              className="form-select"
              value={statsForm.bowling_status}
              onChange={(e) => setStatsForm((prev) => ({ ...prev, bowling_status: e.target.value }))}
            >
              <option value="did_not_bowl">Did Not Bowl</option>
              <option value="bowled">Bowled</option>
            </select>
          </FormField>

          {statsForm.bowling_status === 'bowled' && (
            <div className="grid-2col">
              <FormField label="Overs (e.g. 3.4)" htmlFor="stats-overs">
                <input
                  id="stats-overs"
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
                  max="10"
                  className="form-input"
                  value={statsForm.wickets_taken}
                  onChange={(e) => setStatsForm((prev) => ({ ...prev, wickets_taken: e.target.value }))}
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
              <FormField label="Maidens" htmlFor="stats-maidens">
                <input
                  id="stats-maidens"
                  type="number"
                  min="0"
                  className="form-input"
                  value={statsForm.maidens}
                  onChange={(e) => setStatsForm((prev) => ({ ...prev, maidens: e.target.value }))}
                />
              </FormField>
            </div>
          )}

          <div className="grid-2col">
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
            <FormField label="Run Outs" htmlFor="stats-runouts">
              <input
                id="stats-runouts"
                type="number"
                min="0"
                className="form-input"
                value={statsForm.run_outs}
                onChange={(e) => setStatsForm((prev) => ({ ...prev, run_outs: e.target.value }))}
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
