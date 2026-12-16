import { useCallback, useEffect, useMemo, useState } from 'react';
import { createTeam, updateTeam } from '../api/teamsApi.js';
import { listUsers } from '../api/usersApi.js';
import Button from '../components/ui/Button.jsx';
import Card from '../components/ui/Card.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import FormField from '../components/ui/FormField.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import { ROLES } from '../utils/permissions.js';

export default function TeamSetupPage() {
  const { user } = useAuth();
  const { activeTeam, reloadTeams, setActiveTeamId, error: teamsError } = useTeam();
  const isAdmin = user?.role === ROLES.ADMIN;

  const [mode, setMode] = useState('create');
  const [values, setValues] = useState({
    name: '',
    club_or_academy: '',
    age_group_or_division: '',
    season: '',
    manager_user_id: '',
    coach_user_ids: [],
  });
  const [managerOptions, setManagerOptions] = useState([]);
  const [coachOptions, setCoachOptions] = useState([]);
  const [usersError, setUsersError] = useState(null);
  const [formError, setFormError] = useState('');
  const [submitError, setSubmitError] = useState(null);
  const [successMsg, setSuccessMsg] = useState('');
  const [saving, setSaving] = useState(false);

  const loadAssignableUsers = useCallback(async () => {
    setUsersError(null);
    try {
      if (isAdmin) {
        const [managers, admins, coaches] = await Promise.all([
          listUsers({ role: 'manager' }),
          listUsers({ role: 'admin' }),
          listUsers({ role: 'coach' }),
        ]);
        const combinedManagers = [...managers, ...admins].filter(
          (item, index, arr) => arr.findIndex((u) => u.user_id === item.user_id) === index,
        );
        combinedManagers.sort((a, b) => String(a.full_name).localeCompare(String(b.full_name)));
        setManagerOptions(combinedManagers);
        setCoachOptions(coaches);
      } else {
        const coaches = await listUsers({ role: 'coach' });
        setManagerOptions([]);
        setCoachOptions(coaches);
      }
    } catch (err) {
      setUsersError(err);
    }
  }, [isAdmin]);

  useEffect(() => {
    loadAssignableUsers();
  }, [loadAssignableUsers]);

  useEffect(() => {
    if (mode === 'edit' && activeTeam) {
      setValues({
        name: activeTeam.name || '',
        club_or_academy: activeTeam.club_or_academy || '',
        age_group_or_division: activeTeam.age_group_or_division || '',
        season: activeTeam.season || '',
        manager_user_id: activeTeam.manager_user_id || '',
        coach_user_ids: Array.isArray(activeTeam.coach_user_ids) ? activeTeam.coach_user_ids : [],
      });
    } else if (mode === 'create') {
      setValues({
        name: '',
        club_or_academy: '',
        age_group_or_division: '',
        season: '',
        manager_user_id: user?.user_id || '',
        coach_user_ids: [],
      });
    }
  }, [mode, activeTeam, user]);

  const userDirectory = useMemo(() => {
    const map = new Map();
    [...managerOptions, ...coachOptions].forEach((u) => map.set(u.user_id, u));
    return map;
  }, [managerOptions, coachOptions]);

  const handleManagerChange = (nextManagerId) => {
    setValues((prev) => ({
      ...prev,
      manager_user_id: nextManagerId,
      coach_user_ids: prev.coach_user_ids.filter((id) => id !== nextManagerId),
    }));
  };

  const handleCoachToggle = (coachId) => {
    setValues((prev) => {
      const exists = prev.coach_user_ids.includes(coachId);
      const nextCoaches = exists
        ? prev.coach_user_ids.filter((id) => id !== coachId)
        : [...prev.coach_user_ids, coachId];
      return { ...prev, coach_user_ids: nextCoaches };
    });
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!values.name.trim()) {
      setFormError('Team name is required.');
      return;
    }

    setFormError('');
    setSubmitError(null);
    setSuccessMsg('');
    setSaving(true);
    try {
      const payload = {
        name: values.name.trim(),
        club_or_academy: values.club_or_academy.trim() || null,
        sport_type: 'cricket',
        age_group_or_division: values.age_group_or_division.trim() || null,
        season: values.season.trim() || null,
        coach_user_ids: values.coach_user_ids,
      };
      if (isAdmin && values.manager_user_id) {
        payload.manager_user_id = values.manager_user_id;
      }

      if (mode === 'edit' && activeTeam) {
        await updateTeam(activeTeam.team_id, payload);
        setSuccessMsg('Team metadata and staff assignments updated.');
      } else {
        const created = await createTeam(payload);
        if (created?.team_id) setActiveTeamId(created.team_id);
        setSuccessMsg('Cricket team created.');
      }
      await Promise.all([reloadTeams(), loadAssignableUsers()]);
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Team Setup</h1>
          <p className="page-subtitle">Create or update cricket teams, managers, and coaching staff</p>
        </div>
        {activeTeam && (
          <div className="row-wrap">
            <Button variant={mode === 'create' ? 'primary' : 'secondary'} size="sm" onClick={() => setMode('create')}>
              New Team
            </Button>
            <Button variant={mode === 'edit' ? 'primary' : 'secondary'} size="sm" onClick={() => setMode('edit')}>
              Edit Active Team
            </Button>
          </div>
        )}
      </div>

      {teamsError && <ErrorBanner error={teamsError} pendingPhase="Phase 3" pendingFeature="Team management" />}
      {usersError && <ErrorBanner error={usersError} pendingFeature="User assignment directory" />}
      {submitError && <ErrorBanner error={submitError} pendingPhase="Phase 3" pendingFeature="Team creation/update" />}
      {successMsg && <div className="alert alert-success">{successMsg}</div>}

      <Card title={mode === 'edit' && activeTeam ? `Edit ${activeTeam.name}` : 'Create Cricket Team'}>
        <form onSubmit={handleSubmit} noValidate>
          <FormField label="Team Name" htmlFor="team-name" error={formError}>
            <input
              id="team-name"
              className="form-input"
              value={values.name}
              onChange={(e) => setValues((prev) => ({ ...prev, name: e.target.value }))}
              required
            />
          </FormField>

          <FormField label="Club or Academy" htmlFor="team-club">
            <input
              id="team-club"
              className="form-input"
              value={values.club_or_academy}
              onChange={(e) => setValues((prev) => ({ ...prev, club_or_academy: e.target.value }))}
            />
          </FormField>

          <div className="grid-2col">
            <FormField label="Age Group / Division" htmlFor="team-division">
              <input
                id="team-division"
                className="form-input"
                value={values.age_group_or_division}
                onChange={(e) => setValues((prev) => ({ ...prev, age_group_or_division: e.target.value }))}
              />
            </FormField>

            <FormField label="Season" htmlFor="team-season">
              <input
                id="team-season"
                className="form-input"
                placeholder="e.g. 2026-27"
                value={values.season}
                onChange={(e) => setValues((prev) => ({ ...prev, season: e.target.value }))}
              />
            </FormField>
          </div>

          {isAdmin ? (
            <FormField
              label="Assigned Team Manager"
              htmlFor="team-manager"
              helpText="Admins can assign or reassign a Manager (or Admin) to own this team."
            >
              <select
                id="team-manager"
                className="form-select"
                value={values.manager_user_id}
                onChange={(e) => handleManagerChange(e.target.value)}
              >
                <option value="">Select a manager...</option>
                {managerOptions.map((mgr) => (
                  <option key={mgr.user_id} value={mgr.user_id}>
                    {mgr.full_name} ({mgr.email}) — {mgr.role}
                  </option>
                ))}
              </select>
            </FormField>
          ) : (
            mode === 'edit' &&
            activeTeam && (
              <FormField label="Assigned Team Manager" htmlFor="team-manager-readonly">
                <input
                  id="team-manager-readonly"
                  className="form-input"
                  value={user?.user_id === activeTeam.manager_user_id ? `${user.full_name} (${user.email})` : activeTeam.manager_user_id}
                  disabled
                />
              </FormField>
            )
          )}

          <div className="form-field">
            <span className="form-label">Assigned Coaches</span>
            {coachOptions.length === 0 ? (
              <p className="muted" style={{ margin: 0, fontSize: 'var(--text-sm)' }}>
                No active coach accounts found. Provision or promote a coach account to assign coaching staff.
              </p>
            ) : (
              <div className="stack" style={{ gap: 'var(--space-2)' }} role="group" aria-label="Assigned Coaches">
                {coachOptions.map((coach) => {
                  const isAssignedManager = coach.user_id === values.manager_user_id;
                  const checked = values.coach_user_ids.includes(coach.user_id);
                  return (
                    <label
                      key={coach.user_id}
                      style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', cursor: isAssignedManager ? 'not-allowed' : 'pointer' }}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={isAssignedManager}
                        onChange={() => handleCoachToggle(coach.user_id)}
                      />
                      <span>
                        {coach.full_name} ({coach.email})
                        {isAssignedManager ? ' — currently selected as Manager' : ''}
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          {mode === 'edit' && activeTeam && (
            <p className="muted" style={{ fontSize: 'var(--text-xs)', marginBottom: 'var(--space-4)' }}>
              Current staff summary: Manager —{' '}
              {userDirectory.get(activeTeam.manager_user_id)?.full_name || activeTeam.manager_user_id}; Coaches —{' '}
              {activeTeam.coach_user_ids?.length
                ? activeTeam.coach_user_ids.map((id) => userDirectory.get(id)?.full_name || id).join(', ')
                : 'None assigned'}
            </p>
          )}

          <Button type="submit" disabled={saving}>
            {saving ? 'Saving...' : mode === 'edit' && activeTeam ? 'Update Team' : 'Create Team'}
          </Button>
        </form>
      </Card>
    </div>
  );
}
