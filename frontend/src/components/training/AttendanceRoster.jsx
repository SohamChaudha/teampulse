import { useEffect, useState } from 'react';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';

const STATUS_VARIANT = {
  present: 'success',
  late: 'warning',
  excused: 'info',
  absent: 'danger',
};

export default function AttendanceRoster({
  session,
  players = [],
  attendanceRecords = [],
  canManage,
  onSaveAttendance,
}) {
  const [drafts, setDrafts] = useState({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);
  const [saveSuccess, setSaveSuccess] = useState(false);

  useEffect(() => {
    const initial = {};
    for (const player of players) {
      const existing = attendanceRecords.find((r) => r.player_id === player.player_id);
      initial[player.player_id] = {
        status: existing?.status || 'present',
        remarks: existing?.remarks || '',
      };
    }
    setDrafts(initial);
    setSaveError(null);
    setSaveSuccess(false);
  }, [session?.session_id, players, attendanceRecords]);

  if (!session) return null;

  const handleStatusChange = (playerId, status) => {
    setSaveSuccess(false);
    setDrafts((prev) => ({
      ...prev,
      [playerId]: { ...(prev[playerId] || {}), status },
    }));
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveError(null);
    setSaveSuccess(false);
    try {
      const records = Object.entries(drafts).map(([player_id, item]) => ({
        player_id,
        status: item.status,
        remarks: item.remarks || null,
      }));
      await onSaveAttendance(session.session_id, { records });
      setSaveSuccess(true);
    } catch (err) {
      setSaveError(err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="stack">
      {saveError && (
        <ErrorBanner error={saveError} pendingPhase="Phase 4/5" pendingFeature="Attendance tracking" />
      )}
      {saveSuccess && (
        <div className="alert alert-success" role="status">
          Attendance updated for {session.title}.
        </div>
      )}

      {players.length === 0 ? (
        <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>
          No squad players loaded to mark attendance.
        </p>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Player</th>
                <th>Role</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {players.map((player) => {
                const entry = drafts[player.player_id] || { status: 'present' };
                return (
                  <tr key={player.player_id}>
                    <td style={{ fontWeight: 600 }}>{player.full_name}</td>
                    <td>{player.playing_role}</td>
                    <td>
                      {canManage ? (
                        <select
                          className="form-select"
                          style={{ width: 'auto', minHeight: '34px' }}
                          value={entry.status}
                          onChange={(e) => handleStatusChange(player.player_id, e.target.value)}
                          aria-label={`Attendance for ${player.full_name}`}
                        >
                          <option value="present">Present</option>
                          <option value="late">Late</option>
                          <option value="excused">Excused</option>
                          <option value="absent">Absent</option>
                        </select>
                      ) : (
                        <Badge variant={STATUS_VARIANT[entry.status] || 'neutral'}>
                          {entry.status}
                        </Badge>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {canManage && players.length > 0 && (
        <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
          <Button onClick={handleSave} disabled={saving}>
            {saving ? 'Saving Attendance...' : 'Save Attendance'}
          </Button>
        </div>
      )}
    </div>
  );
}
