import { useEffect, useState } from 'react';
import { createTeam, updateTeam } from '../api/teamsApi.js';
import Button from '../components/ui/Button.jsx';
import Card from '../components/ui/Card.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import FormField from '../components/ui/FormField.jsx';
import { useTeam } from '../hooks/useTeam.js';

export default function TeamSetupPage() {
  const { activeTeam, reloadTeams, setActiveTeamId, error: teamsError } = useTeam();
  const [mode, setMode] = useState('create');
  const [values, setValues] = useState({
    name: '',
    club_or_academy: '',
    age_group_or_division: '',
    season: '',
  });
  const [formError, setFormError] = useState('');
  const [submitError, setSubmitError] = useState(null);
  const [successMsg, setSuccessMsg] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (mode === 'edit' && activeTeam) {
      setValues({
        name: activeTeam.name || '',
        club_or_academy: activeTeam.club_or_academy || '',
        age_group_or_division: activeTeam.age_group_or_division || '',
        season: activeTeam.season || '',
      });
    } else if (mode === 'create') {
      setValues({ name: '', club_or_academy: '', age_group_or_division: '', season: '' });
    }
  }, [mode, activeTeam]);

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
      };

      if (mode === 'edit' && activeTeam) {
        await updateTeam(activeTeam.team_id, payload);
        setSuccessMsg('Team metadata updated.');
      } else {
        const created = await createTeam(payload);
        if (created?.team_id) setActiveTeamId(created.team_id);
        setSuccessMsg('Cricket team created.');
      }
      await reloadTeams();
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
          <p className="page-subtitle">Create or update cricket team metadata</p>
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

          <Button type="submit" disabled={saving}>
            {saving ? 'Saving...' : mode === 'edit' && activeTeam ? 'Update Team' : 'Create Team'}
          </Button>
        </form>
      </Card>
    </div>
  );
}
