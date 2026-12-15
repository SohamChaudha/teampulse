import { useEffect, useState } from 'react';
import { validateTrainingSessionForm } from '../../utils/validators.js';
import Button from '../ui/Button.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import FormField from '../ui/FormField.jsx';
import Modal from '../ui/Modal.jsx';

const EMPTY_SESSION = {
  title: '',
  focus_area: 'batting',
  session_date: '',
  location: '',
  coach_notes: '',
};

export default function TrainingSessionModal({ isOpen, onClose, onSubmit }) {
  const [values, setValues] = useState(EMPTY_SESSION);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setValues(EMPTY_SESSION);
    setErrors({});
    setSubmitError(null);
  }, [isOpen]);

  const handleChange = (field) => (e) => {
    setValues((prev) => ({ ...prev, [field]: e.target.value }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const validationErrors = validateTrainingSessionForm(values);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      return;
    }

    setErrors({});
    setSubmitError(null);
    setSaving(true);
    try {
      await onSubmit({
        title: values.title.trim(),
        focus_area: values.focus_area,
        session_date: values.session_date,
        location: values.location.trim(),
        coach_notes: values.coach_notes.trim() || null,
      });
      onClose();
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal isOpen={isOpen} title="Schedule Training Session" onClose={onClose}>
      <form onSubmit={handleSubmit} noValidate>
        {submitError && (
          <div style={{ marginBottom: 'var(--space-4)' }}>
            <ErrorBanner error={submitError} pendingPhase="Phase 4/5" pendingFeature="Training scheduling" />
          </div>
        )}

        <FormField label="Session Title" htmlFor="session-title" error={errors.title}>
          <input
            id="session-title"
            className="form-input"
            value={values.title}
            onChange={handleChange('title')}
            required
          />
        </FormField>

        <div className="grid-2col">
          <FormField label="Focus Area" htmlFor="session-focus">
            <select
              id="session-focus"
              className="form-select"
              value={values.focus_area}
              onChange={handleChange('focus_area')}
            >
              <option value="batting">Batting</option>
              <option value="bowling">Bowling</option>
              <option value="fielding">Fielding</option>
              <option value="fitness">Fitness</option>
              <option value="match_prep">Match Prep</option>
            </select>
          </FormField>

          <FormField label="Date & Time" htmlFor="session-date" error={errors.session_date}>
            <input
              id="session-date"
              type="datetime-local"
              className="form-input"
              value={values.session_date}
              onChange={handleChange('session_date')}
              required
            />
          </FormField>
        </div>

        <FormField label="Location" htmlFor="session-location" error={errors.location}>
          <input
            id="session-location"
            className="form-input"
            value={values.location}
            onChange={handleChange('location')}
            required
          />
        </FormField>

        <FormField label="Coach Notes" htmlFor="session-notes">
          <textarea
            id="session-notes"
            rows="2"
            className="form-textarea"
            value={values.coach_notes}
            onChange={handleChange('coach_notes')}
          />
        </FormField>

        <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" disabled={saving}>
            {saving ? 'Scheduling...' : 'Create Session'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
