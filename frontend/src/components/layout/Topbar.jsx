import { useEffect, useState } from 'react';
import { LogOut, Menu } from 'lucide-react';
import { getHealth } from '../../api/systemApi.js';
import { useAuth } from '../../hooks/useAuth.js';
import { useTeam } from '../../hooks/useTeam.js';
import { getRoleLabel } from '../../utils/permissions.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';

export default function Topbar({ onToggleMenu }) {
  const { user, logout } = useAuth();
  const { teams, activeTeamId, setActiveTeamId } = useTeam();
  const [backendStatus, setBackendStatus] = useState('checking');

  useEffect(() => {
    let active = true;
    getHealth()
      .then((res) => {
        if (active) setBackendStatus(res?.status === 'ok' ? 'online' : 'offline');
      })
      .catch(() => {
        if (active) setBackendStatus('offline');
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <header className="topbar">
      <div className="row-wrap">
        <Button
          variant="secondary"
          size="sm"
          className="mobile-menu-btn"
          onClick={onToggleMenu}
          aria-label="Toggle navigation menu"
        >
          <Menu size={18} />
        </Button>

        {teams.length > 0 && (
          <label className="row-wrap" style={{ gap: '8px', fontSize: '0.875rem' }}>
            <span style={{ color: 'var(--color-text-muted)', fontWeight: 600 }}>Team:</span>
            <select
              className="form-select"
              style={{ width: 'auto', minHeight: '36px', padding: '4px 10px' }}
              value={activeTeamId}
              onChange={(e) => setActiveTeamId(e.target.value)}
              aria-label="Select active cricket team"
            >
              {teams.map((team) => (
                <option key={team.team_id} value={team.team_id}>
                  {team.name}
                </option>
              ))}
            </select>
          </label>
        )}

        <Badge variant={backendStatus === 'online' ? 'success' : 'neutral'}>
          API {backendStatus === 'online' ? 'Connected' : backendStatus === 'checking' ? 'Checking' : 'Offline'}
        </Badge>
      </div>

      <div className="row-wrap">
        {user && (
          <>
            <div style={{ textAlign: 'right', fontSize: '0.85rem' }}>
              <div style={{ fontWeight: 600 }}>{user.full_name}</div>
              <Badge variant="info">{getRoleLabel(user.role)}</Badge>
            </div>
            <Button variant="secondary" size="sm" onClick={logout}>
              <LogOut size={15} /> Logout
            </Button>
          </>
        )}
      </div>
    </header>
  );
}
