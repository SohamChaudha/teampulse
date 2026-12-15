import { useCallback, useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import { listTeamPlayers } from '../api/playersApi.js';
import {
  createTrainingSession,
  getSessionAttendance,
  listTrainingSessions,
  markSessionAttendance,
} from '../api/trainingApi.js';
import AttendanceRoster from '../components/training/AttendanceRoster.jsx';
import TrainingSessionModal from '../components/training/TrainingSessionModal.jsx';
import Badge from '../components/ui/Badge.jsx';
import Button from '../components/ui/Button.jsx';
import Card from '../components/ui/Card.jsx';
import EmptyState from '../components/ui/EmptyState.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import { formatDateTime } from '../utils/formatters.js';
import { canManageTraining } from '../utils/permissions.js';

export default function TrainingPage() {
  const { user } = useAuth();
  const { activeTeamId, activeTeam } = useTeam();
  const [sessions, setSessions] = useState([]);
  const [players, setPlayers] = useState([]);
  const [selectedSession, setSelectedSession] = useState(null);
  const [attendanceRecords, setAttendanceRecords] = useState([]);
  const [loading, setLoading] = useState(false);
  const [attendanceLoading, setAttendanceLoading] = useState(false);
  const [error, setError] = useState(null);
  const [attendanceError, setAttendanceError] = useState(null);
  const [modalOpen, setModalOpen] = useState(false);

  const allowManage = canManageTraining(user);

  const loadTrainingData = useCallback(async () => {
    if (!activeTeamId) return;
    setLoading(true);
    setError(null);
    const [sessionsRes, playersRes] = await Promise.allSettled([
      listTrainingSessions(activeTeamId),
      listTeamPlayers(activeTeamId),
    ]);

    if (sessionsRes.status === 'fulfilled') {
      const list = sessionsRes.value;
      setSessions(list);
      setSelectedSession((prev) => {
        if (prev && list.some((s) => s.session_id === prev.session_id)) {
          return list.find((s) => s.session_id === prev.session_id);
        }
        return list[0] || null;
      });
    } else {
      setError(sessionsRes.reason);
    }

    if (playersRes.status === 'fulfilled') {
      setPlayers(playersRes.value);
    }
    setLoading(false);
  }, [activeTeamId]);

  useEffect(() => {
    loadTrainingData();
  }, [loadTrainingData]);

  useEffect(() => {
    if (!selectedSession?.session_id) {
      setAttendanceRecords([]);
      return;
    }
    setAttendanceLoading(true);
    setAttendanceError(null);
    getSessionAttendance(selectedSession.session_id)
      .then((records) => setAttendanceRecords(records))
      .catch((err) => setAttendanceError(err))
      .finally(() => setAttendanceLoading(false));
  }, [selectedSession?.session_id]);

  const handleCreateSession = async (payload) => {
    await createTrainingSession(activeTeamId, payload);
    await loadTrainingData();
  };

  const handleSaveAttendance = async (sessionId, payload) => {
    await markSessionAttendance(sessionId, payload);
    const refreshed = await getSessionAttendance(sessionId);
    setAttendanceRecords(refreshed);
  };

  if (!activeTeamId) {
    return <EmptyState title="Select a Team" description="Choose or create a cricket team to manage training." />;
  }

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Training &amp; Attendance</h1>
          <p className="page-subtitle">{activeTeam?.name} training schedule and squad attendance</p>
        </div>
        {allowManage && (
          <Button onClick={() => setModalOpen(true)}>
            <Plus size={16} /> Schedule Session
          </Button>
        )}
      </div>

      {loading ? (
        <LoadingSpinner label="Loading training sessions..." />
      ) : error ? (
        <ErrorBanner error={error} onRetry={loadTrainingData} pendingPhase="Phase 4/5" pendingFeature="Training sessions" />
      ) : (
        <div className="grid-2col">
          <Card title="Training Sessions">
            {sessions.length === 0 ? (
              <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>No training sessions scheduled yet.</p>
            ) : (
              <div className="stack">
                {sessions.map((s) => {
                  const isSelected = selectedSession?.session_id === s.session_id;
                  return (
                    <div
                      key={s.session_id}
                      style={{
                        border: `1px solid ${isSelected ? 'var(--color-primary)' : 'var(--color-border)'}`,
                        borderRadius: 'var(--radius-md)',
                        padding: 'var(--space-3)',
                        background: isSelected ? 'var(--color-primary-soft)' : 'var(--color-surface)',
                      }}
                    >
                      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                        <strong>{s.title}</strong>
                        <Badge variant="info">{s.focus_area}</Badge>
                      </div>
                      <div style={{ fontSize: '0.85rem', color: 'var(--color-text-muted)', margin: '6px 0' }}>
                        {s.location} • {formatDateTime(s.session_date)}
                      </div>
                      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                        <Button variant="secondary" size="sm" onClick={() => setSelectedSession(s)}>
                          {isSelected ? 'Viewing Attendance' : 'View Attendance'}
                        </Button>
                        {allowManage && (
                          <Button
                            variant="secondary"
                            size="sm"
                            disabled
                            title="Session editing awaits a future training session update endpoint (documented Phase 1 API gap)"
                          >
                            Edit Session (Pending API)
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          <Card title={selectedSession ? `Attendance: ${selectedSession.title}` : 'Session Attendance'}>
            {!selectedSession ? (
              <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>
                Select a training session to view or record attendance.
              </p>
            ) : attendanceLoading ? (
              <LoadingSpinner label="Loading attendance..." />
            ) : attendanceError ? (
              <ErrorBanner error={attendanceError} pendingPhase="Phase 4/5" pendingFeature="Session attendance" />
            ) : (
              <AttendanceRoster
                session={selectedSession}
                players={players}
                attendanceRecords={attendanceRecords}
                canManage={allowManage}
                onSaveAttendance={handleSaveAttendance}
              />
            )}
          </Card>
        </div>
      )}

      <TrainingSessionModal
        isOpen={modalOpen}
        onClose={() => setModalOpen(false)}
        onSubmit={handleCreateSession}
      />
    </div>
  );
}
