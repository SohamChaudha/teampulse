import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus } from 'lucide-react';
import {
  createPlayer,
  listTeamPlayers,
  removeOrArchivePlayer,
  updatePlayer,
} from '../api/playersApi.js';
import { listUsers } from '../api/usersApi.js';
import PlayerFilters from '../components/players/PlayerFilters.jsx';
import PlayerFormModal from '../components/players/PlayerFormModal.jsx';
import Badge from '../components/ui/Badge.jsx';
import Button from '../components/ui/Button.jsx';
import Card from '../components/ui/Card.jsx';
import DataTable from '../components/ui/DataTable.jsx';
import EmptyState from '../components/ui/EmptyState.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import LoadingSpinner from '../components/ui/LoadingSpinner.jsx';
import Modal from '../components/ui/Modal.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import { canManagePlayers, canUpdatePlayerStatus } from '../utils/permissions.js';

const STATUS_BADGE = {
  active: 'success',
  injured: 'warning',
  inactive: 'neutral',
};

export default function PlayersPage() {
  const { user } = useAuth();
  const { activeTeamId, activeTeam } = useTeam();
  const [players, setPlayers] = useState([]);
  const [playerUsers, setPlayerUsers] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);

  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [sortBy, setSortBy] = useState('name_asc');

  const [modalOpen, setModalOpen] = useState(false);
  const [editingPlayer, setEditingPlayer] = useState(null);
  const [confirmTarget, setConfirmTarget] = useState(null);
  const [removing, setRemoving] = useState(false);

  const allowFullCrud = canManagePlayers(user);
  const allowStatusEdit = canUpdatePlayerStatus(user);

  const loadPlayers = useCallback(async () => {
    if (!activeTeamId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await listTeamPlayers(activeTeamId);
      setPlayers(data);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [activeTeamId]);

  const loadPlayerUsers = useCallback(async () => {
    if (!allowFullCrud || !modalOpen) {
      return;
    }
    try {
      const accounts = await listUsers({ role: 'player' });
      setPlayerUsers(accounts);
    } catch {
      setPlayerUsers([]);
    }
  }, [allowFullCrud, modalOpen]);

  useEffect(() => {
    loadPlayers();
  }, [loadPlayers]);

  useEffect(() => {
    loadPlayerUsers();
  }, [loadPlayerUsers]);

  const filteredPlayers = useMemo(() => {
    const query = search.trim().toLowerCase();
    const list = players.filter((p) => {
      if (query && !String(p.full_name || '').toLowerCase().includes(query)) return false;
      if (roleFilter && p.playing_role !== roleFilter) return false;
      if (statusFilter && p.status !== statusFilter) return false;
      return true;
    });

    list.sort((a, b) => {
      if (sortBy === 'jersey_asc') return (a.jersey_number ?? 999) - (b.jersey_number ?? 999);
      if (sortBy === 'runs_desc') return (b.career_summary?.runs ?? 0) - (a.career_summary?.runs ?? 0);
      if (sortBy === 'wickets_desc') return (b.career_summary?.wickets ?? 0) - (a.career_summary?.wickets ?? 0);
      return String(a.full_name || '').localeCompare(String(b.full_name || ''));
    });

    return list;
  }, [players, search, roleFilter, statusFilter, sortBy]);

  const handleSavePlayer = async (payload) => {
    if (editingPlayer) {
      await updatePlayer(editingPlayer.player_id, payload);
    } else {
      await createPlayer(activeTeamId, payload);
    }
    await Promise.all([loadPlayers(), loadPlayerUsers()]);
  };

  const handleConfirmRemoveOrArchive = async () => {
    if (!confirmTarget) return;
    setRemoving(true);
    setActionError(null);
    try {
      await removeOrArchivePlayer(confirmTarget.player_id);
      setConfirmTarget(null);
      await loadPlayers();
    } catch (err) {
      setActionError(err);
      setConfirmTarget(null);
    } finally {
      setRemoving(false);
    }
  };

  if (!activeTeamId) {
    return <EmptyState title="Select a Team" description="Choose or create a cricket team to view its players." />;
  }

  const columns = [
    { key: 'jersey_number', label: '#', numeric: true, render: (r) => r.jersey_number ?? '—' },
    {
      key: 'full_name',
      label: 'Player',
      render: (r) => (
        <Link to={`/players/${r.player_id}`} style={{ fontWeight: 600 }}>
          {r.full_name}
        </Link>
      ),
    },
    { key: 'playing_role', label: 'Role' },
    { key: 'batting_style', label: 'Batting' },
    { key: 'bowling_style', label: 'Bowling' },
    {
      key: 'status',
      label: 'Status',
      render: (r) => <Badge variant={STATUS_BADGE[r.status] || 'neutral'}>{r.status}</Badge>,
    },
    {
      key: 'runs',
      label: 'Runs',
      numeric: true,
      render: (r) => r.career_summary?.runs ?? 0,
    },
    {
      key: 'wickets',
      label: 'Wickets',
      numeric: true,
      render: (r) => r.career_summary?.wickets ?? 0,
    },
  ];

  if (allowFullCrud || allowStatusEdit) {
    columns.push({
      key: 'actions',
      label: 'Actions',
      render: (r) => (
        <div className="row-wrap">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setEditingPlayer(r);
              setModalOpen(true);
            }}
          >
            {allowFullCrud ? 'Edit' : 'Update Status'}
          </Button>
          {allowFullCrud && (
            <Button variant="danger" size="sm" onClick={() => setConfirmTarget(r)}>
              Remove / Archive
            </Button>
          )}
        </div>
      ),
    });
  }

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Squad Players</h1>
          <p className="page-subtitle">{activeTeam?.name} cricket roster and player status</p>
        </div>
        {allowFullCrud && (
          <Button
            onClick={() => {
              setEditingPlayer(null);
              setModalOpen(true);
            }}
          >
            <Plus size={16} /> Add Player
          </Button>
        )}
      </div>

      <PlayerFilters
        search={search}
        onSearchChange={setSearch}
        roleFilter={roleFilter}
        onRoleFilterChange={setRoleFilter}
        statusFilter={statusFilter}
        onStatusFilterChange={setStatusFilter}
        sortBy={sortBy}
        onSortByChange={setSortBy}
      />

      {actionError && (
        <ErrorBanner error={actionError} pendingPhase="Phase 3" pendingFeature="Player removal/archival" />
      )}

      {loading ? (
        <LoadingSpinner label="Loading squad roster..." />
      ) : error ? (
        <ErrorBanner error={error} onRetry={loadPlayers} pendingPhase="Phase 3" pendingFeature="Player roster" />
      ) : (
        <Card>
          <DataTable
            columns={columns}
            rows={filteredPlayers}
            keyField="player_id"
            emptyMessage="No players match the current filters."
          />
        </Card>
      )}

      <PlayerFormModal
        isOpen={modalOpen}
        initialPlayer={editingPlayer}
        statusOnly={Boolean(editingPlayer && !allowFullCrud && allowStatusEdit)}
        playerUsers={playerUsers}
        onClose={() => setModalOpen(false)}
        onSubmit={handleSavePlayer}
      />

      <Modal
        isOpen={Boolean(confirmTarget)}
        title="Remove / Archive Player"
        onClose={() => setConfirmTarget(null)}
      >
        <p>
          Are you sure you want to remove or archive <strong>{confirmTarget?.full_name}</strong> from the active squad?
          This calls <code>DELETE /api/v1/players/{confirmTarget?.player_id}</code> per the Phase 1 API specification.
        </p>
        <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
          <Button variant="secondary" onClick={() => setConfirmTarget(null)} disabled={removing}>
            Cancel
          </Button>
          <Button variant="danger" onClick={handleConfirmRemoveOrArchive} disabled={removing}>
            {removing ? 'Processing...' : 'Confirm Remove / Archive'}
          </Button>
        </div>
      </Modal>
    </div>
  );
}
