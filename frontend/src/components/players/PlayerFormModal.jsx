import { useEffect, useState } from 'react';
import { validatePlayerForm } from '../../utils/validators.js';
import Button from '../ui/Button.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import FormField from '../ui/FormField.jsx';
import Modal from '../ui/Modal.jsx';

const EMPTY_FORM = {
  full_name: '',
  jersey_number: '',
  date_of_birth: '',
  playing_role: 'batsman',
  batting_style: 'Right-hand bat',
  bowling_style: 'None',
  status: 'active',
  linked_user_id: '',
};

export default function PlayerFormModal({
  isOpen,
  initialPlayer,
  statusOnly = false,
  playerUsers = [],
  onClose,
  onSubmit,
}) {
  const [values, setValues] = useState(EMPTY_FORM);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (initialPlayer) {
      setValues({
        full_name: initialPlayer.full_name || '',
        jersey_number: initialPlayer.jersey_number ?? '',
        date_of_birth: initialPlayer.date_of_birth || '',
        playing_role: initialPlayer.playing_role || 'batsman',
        batting_style: initialPlayer.batting_style || 'Right-hand bat',
        bowling_style: initialPlayer.bowling_style || 'None',
        status: initialPlayer.status || 'active',
        linked_user_id: initialPlayer.linked_user_id || '',
      });
    } else {
      setValues(EMPTY_FORM);
    }
    setErrors({});
    setSubmitError(null);
  }, [initialPlayer, isOpen]);

  const handleChange = (field) => (e) => {
    setValues((prev) => ({ ...prev, [field]: e.target.value }));
  };

  const eligibleUsers = playerUsers.filter(
    (u) =>
      !u.player_id ||
      u.player_id === initialPlayer?.player_id ||
      u.user_id === initialPlayer?.linked_user_id,
  );

  const handleSubmit = async (e) => {
    e.preventDefault();
    const validationErrors = statusOnly ? {} : validatePlayerForm(values);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      return;
    }

    setErrors({});
    setSubmitError(null);
    setSaving(true);
    try {
      const payload = statusOnly
        ? { status: values.status }
        : {
            full_name: values.full_name.trim(),
            jersey_number: values.jersey_number === '' ? null : Number(values.jersey_number),
            date_of_birth: values.date_of_birth || null,
            playing_role: values.playing_role,
            batting_style: values.batting_style.trim(),
            bowling_style: values.bowling_style.trim(),
            status: values.status,
            linked_user_id: values.linked_user_id || null,
          };
      await onSubmit(payload);
      onClose();
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSaving(false);
    }
  };

  const title = initialPlayer
    ? statusOnly
      ? `Update Status: ${initialPlayer.full_name}`
      : `Edit Player: ${initialPlayer.full_name}`
    : 'Add Cricket Player';

  return (
    <Modal isOpen={isOpen} title={title} onClose={onClose}>
      <form onSubmit={handleSubmit} noValidate>
        {submitError && (
          <div style={{ marginBottom: 'var(--space-4)' }}>
            <ErrorBanner error={submitError} pendingPhase="Phase 3" pendingFeature="Player management" />
          </div>
        )}

        {!statusOnly && (
          <>
            <FormField label="Full Name" htmlFor="player-full-name" error={errors.full_name}>
              <input
                id="player-full-name"
                className="form-input"
                value={values.full_name}
                onChange={handleChange('full_name')}
                required
              />
            </FormField>

            <div className="grid-2col">
              <FormField label="Jersey Number" htmlFor="player-jersey" error={errors.jersey_number}>
                <input
                  id="player-jersey"
                  type="number"
                  min="0"
                  max="999"
                  className="form-input"
                  value={values.jersey_number}
                  onChange={handleChange('jersey_number')}
                />
              </FormField>

              <FormField label="Date of Birth" htmlFor="player-dob">
                <input
                  id="player-dob"
                  type="date"
                  className="form-input"
                  value={values.date_of_birth}
                  onChange={handleChange('date_of_birth')}
                />
              </FormField>
            </div>

            <FormField label="Playing Role" htmlFor="player-role" error={errors.playing_role}>
              <select
                id="player-role"
                className="form-select"
                value={values.playing_role}
                onChange={handleChange('playing_role')}
              >
                <option value="batsman">Batsman</option>
                <option value="bowler">Bowler</option>
                <option value="all_rounder">All-Rounder</option>
                <option value="wicket_keeper">Wicket-Keeper</option>
              </select>
            </FormField>

            <div className="grid-2col">
              <FormField label="Batting Style" htmlFor="player-bat-style">
                <input
                  id="player-bat-style"
                  className="form-input"
                  value={values.batting_style}
                  onChange={handleChange('batting_style')}
                />
              </FormField>

              <FormField label="Bowling Style" htmlFor="player-bowl-style">
                <input
                  id="player-bowl-style"
                  className="form-input"
                  value={values.bowling_style}
                  onChange={handleChange('bowling_style')}
                />
              </FormField>
            </div>
          </>
        )}

        <FormField label="Availability Status" htmlFor="player-status">
          <select
            id="player-status"
            className="form-select"
            value={values.status}
            onChange={handleChange('status')}
          >
            <option value="active">Active</option>
            <option value="injured">Injured</option>
            <option value="inactive">Inactive</option>
          </select>
        </FormField>

        {!statusOnly && (
          <FormField
            label="Linked Player User Account (Optional)"
            htmlFor="player-linked-user"
            helpText="Associates a registered Player user account with this cricket profile for team access and personal stats."
          >
            <select
              id="player-linked-user"
              className="form-select"
              value={values.linked_user_id}
              onChange={handleChange('linked_user_id')}
            >
              <option value="">Not linked to a user account</option>
              {eligibleUsers.map((u) => (
                <option key={u.user_id} value={u.user_id}>
                  {u.full_name} ({u.email})
                </option>
              ))}
            </select>
          </FormField>
        )}

        <div className="row-wrap" style={{ justifyContent: 'flex-end', marginTop: 'var(--space-4)' }}>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" disabled={saving}>
            {saving ? 'Saving...' : initialPlayer ? 'Save Changes' : 'Add Player'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
