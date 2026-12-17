import { useState } from 'react';
import { GitCompare } from 'lucide-react';
import { compareTeamPlayers } from '../../api/statsApi.js';
import { formatMetric } from '../../utils/formatters.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';
import Card from '../ui/Card.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';

export default function PlayerComparisonCard({ teamId, players = [], matchFormat = '' }) {
  const [selectedIds, setSelectedIds] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [report, setReport] = useState(null);

  const togglePlayer = (playerId) => {
    setSelectedIds((prev) => {
      if (prev.includes(playerId)) return prev.filter((id) => id !== playerId);
      if (prev.length >= 5) return prev;
      return [...prev, playerId];
    });
  };

  const handleCompare = async () => {
    if (!teamId || selectedIds.length < 2) return;
    setLoading(true);
    setError(null);
    try {
      const payload = { player_ids: selectedIds };
      if (matchFormat) payload.match_format = matchFormat;
      const data = await compareTeamPlayers(teamId, payload);
      setReport(data);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card
      title="Side-by-Side Player Comparison"
      actions={
        <Button
          size="sm"
          disabled={!teamId || selectedIds.length < 2 || selectedIds.length > 5 || loading}
          onClick={handleCompare}
        >
          <GitCompare size={15} />
          {loading ? 'Comparing...' : `Compare (${selectedIds.length}/5)`}
        </Button>
      }
    >
      <div className="stack">
        <div className="row-wrap" style={{ gap: 'var(--space-2)' }}>
          {players.length === 0 ? (
            <span className="muted" style={{ fontSize: '0.88rem' }}>
              No squad players available to compare.
            </span>
          ) : (
            players.map((p) => {
              const checked = selectedIds.includes(p.player_id);
              return (
                <label
                  key={p.player_id}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    padding: '4px 10px',
                    borderRadius: 'var(--radius-sm)',
                    border: `1px solid ${checked ? 'var(--color-primary)' : 'var(--color-border)'}`,
                    background: checked ? 'var(--color-primary-soft)' : 'var(--color-surface)',
                    fontSize: '0.84rem',
                    cursor: 'pointer',
                  }}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => togglePlayer(p.player_id)}
                  />
                  {p.full_name} ({p.playing_role})
                </label>
              );
            })
          )}
        </div>

        {error && (
          <ErrorBanner error={error} pendingPhase="Phase 6" pendingFeature="Player comparison" />
        )}

        {report && (
          <div className="stack">
            <div className="row-wrap">
              <Badge variant="info">Format: {report.evaluated_format || 'N/A'}</Badge>
              {report.role_mismatch_warning && (
                <Badge variant="warning">Different Playing Roles</Badge>
              )}
              {report.sample_size_mismatch_warning && (
                <Badge variant="warning">Sample Size Disparity</Badge>
              )}
            </div>

            <div style={{ overflowX: 'auto' }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Player</th>
                    <th>Role</th>
                    <th>Matches</th>
                    <th>Runs</th>
                    <th>Bat Avg</th>
                    <th>SR</th>
                    <th>Wkts</th>
                    <th>Econ</th>
                    <th>Attendance</th>
                  </tr>
                </thead>
                <tbody>
                  {(report.players || []).map((p) => (
                    <tr key={p.player_id}>
                      <td><strong>{p.full_name}</strong></td>
                      <td>{p.playing_role}</td>
                      <td>{p.matches_played}</td>
                      <td>{p.batting?.total_runs ?? 0}</td>
                      <td>{formatMetric(p.batting?.batting_average)}</td>
                      <td>{formatMetric(p.batting?.strike_rate)}</td>
                      <td>{p.bowling?.total_wickets ?? 0}</td>
                      <td>{formatMetric(p.bowling?.economy_rate)}</td>
                      <td>
                        {p.attendance_percentage != null
                          ? `${formatMetric(p.attendance_percentage)}%`
                          : 'N/A'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {Array.isArray(report.coaching_notes) && report.coaching_notes.length > 0 && (
              <div style={{ fontSize: '0.85rem' }}>
                <strong>Coaching Notes:</strong> {report.coaching_notes.join(' ')}
              </div>
            )}

            {Array.isArray(report.caveats) && report.caveats.length > 0 && (
              <div className="alert alert-warning" style={{ fontSize: '0.82rem', margin: 0 }}>
                {report.caveats.join(' ')}
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
