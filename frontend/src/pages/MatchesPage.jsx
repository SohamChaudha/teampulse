import { useCallback, useEffect, useMemo, useState } from 'react';
import { Plus } from 'lucide-react';
import {
  createMatch,
  deleteMatch,
  listTeamMatches,
  updateMatch,
} from '../api/matchesApi.js';
import MatchCard from '../components/matches/MatchCard.jsx';
import MatchFormModal from '../components/matches/MatchFormModal.jsx';
import Button from '../components/ui/Button.jsx';
import EmptyState from '../components/ui/EmptyState.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import { canManageMatches } from '../utils/permissions.js';

export default function MatchesPage() {
  const { user } = useAuth();
  const { activeTeamId, activeTeam } = useTeam();
  const [matches, setMatches] = useState([]);
  const [tab, setTab] = useState('all');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editingMatch, setEditingMatch] = useState(null);

  const allowManage = canManageMatches(user);

  const loadMatches = useCallback(async () => {
    if (!activeTeamId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await listTeamMatches(activeTeamId);
      setMatches(data);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [activeTeamId]);

  useEffect(() => {
    loadMatches();
  }, [loadMatches]);

  const visibleMatches = useMemo(() => {
    if (tab === 'upcoming') {
      return matches.filter((m) => m.status === 'scheduled' || m.status === 'postponed');
    }
    if (tab === 'completed') return matches.filter((m) => m.status === 'completed');
    return matches;
  }, [matches, tab]);

  const handleSaveMatch = async (payload) => {
    if (editingMatch) {
      await updateMatch(editingMatch.match_id, payload);
    } else {
      await createMatch(activeTeamId, payload);
    }
    await loadMatches();
  };

  const handleCancelMatch = async (match) => {
    setActionError(null);
    try {
      await deleteMatch(match.match_id);
      await loadMatches();
    } catch (err) {
      setActionError(err);
    }
  };

  if (!activeTeamId) {
    return <EmptyState title="Select a Team" description="Choose or create a cricket team to view matches." />;
  }

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Cricket Matches</h1>
          <p className="page-subtitle">{activeTeam?.name} fixtures and match results</p>
        </div>
        {allowManage && (
          <Button
            onClick={() => {
              setEditingMatch(null);
              setModalOpen(true);
            }}
          >
            <Plus size={16} /> Schedule Match
          </Button>
        )}
      </div>

      <div className="row-wrap">
        <Button variant={tab === 'all' ? 'primary' : 'secondary'} size="sm" onClick={() => setTab('all')}>
          All Matches
        </Button>
        <Button variant={tab === 'upcoming' ? 'primary' : 'secondary'} size="sm" onClick={() => setTab('upcoming')}>
          Upcoming
        </Button>
        <Button variant={tab === 'completed' ? 'primary' : 'secondary'} size="sm" onClick={() => setTab('completed')}>
          Completed
        </Button>
      </div>

      {actionError && <ErrorBanner error={actionError} pendingPhase="Phase 4" pendingFeature="Match cancellation" />}

      {loading ? (
        <LoadingSpinner label="Loading match schedule..." />
      ) : error ? (
        <ErrorBanner error={error} onRetry={loadMatches} pendingPhase="Phase 4" pendingFeature="Match schedule" />
      ) : visibleMatches.length === 0 ? (
        <EmptyState title="No Matches Found" description="No cricket matches recorded for the selected filter." />
      ) : (
        <div className="grid-2col">
          {visibleMatches.map((match) => (
            <MatchCard
              key={match.match_id}
              match={match}
              canManage={allowManage}
              onEdit={(m) => {
                setEditingMatch(m);
                setModalOpen(true);
              }}
              onCancel={handleCancelMatch}
            />
          ))}
        </div>
      )}

      <MatchFormModal
        isOpen={modalOpen}
        initialMatch={editingMatch}
        onClose={() => setModalOpen(false)}
        onSubmit={handleSaveMatch}
      />
    </div>
  );
}
