import { useEffect, useState } from 'react';
import { localInputToUtcIso, toLocalDateTimeInput } from '../../utils/formatters.js';
import { validateTrainingSessionForm } from '../../utils/validators.js';
import Button from '../ui/Button.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import FormField from '../ui/FormField.jsx';
import Modal from '../ui/Modal.jsx';

const EMPTY_SESSION = {
  title: '',
  training_type: 'batting',
  start_time: '',
  end_time: '',
  venue: '',
  status: 'scheduled',
  description: '',
};

export default function TrainingSessionModal({ isOpen, initialSession, onClose, onSubmit }) {
  const [values, setValues] = useState(EMPTY_SESSION);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (initialSession) {
      setValues({
        title: initialSession.title || '',
        training_type: initialSession.training_type || 'batting',
        start_time: toLocalDateTimeInput(initialSession.start_time),
        end_time: toLocalDateTimeInput(initialSession.end_time),
        venue: initialSession.venue || '',
        status: initialSession.status || 'scheduled',
        description: initialSession.description || '',
      });
    } else {
      setValues(EMPTY_SESSION);
    }
    setErrors({});
    setSubmitError(null);
  }, [initialSession, isOpen]);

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
      const payload = {
        title: values.title.trim(),
        training_type: values.training_type,
        start_time: localInputToUtcIso(values.start_time),
        end_time: localInputToUtcIso(values.end_time),
        venue: values.venue.trim(),
        description: values.description.trim() || null,
      };
      if (initialSession) {
        payload.status = values.status;
      }
      await onSubmit(payload);
      onClose();
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      title={initialSession ? `Edit Session: ${initialSession.title}` : 'Schedule Training Session'}
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} noValidate>
        {submitError && (
          <div style={{ marginBottom: 'var(--space-4)' }}>
            <ErrorBanner error={submitError} pendingPhase="Phase 4" pendingFeature="Training scheduling" />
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
          <FormField label="Training Type" htmlFor="session-type">
            <select
              id="session-type"
              className="form-select"
              value={values.training_type}
              onChange={handleChange('training_type')}
            >
              <option value="batting">Batting</option>
              <option value="bowling">Bowling</option>
              <option value="fielding">Fielding</option>
              <option value="fitness">Fitness</option>
              <option value="wicketkeeping">Wicketkeeping</option>
              <option value="general_practice">General Practice</option>
            </select>
          </FormField>

          <FormField label="Venue" htmlFor="session-venue" error={errors.venue}>
            <input
              id="session-venue"
              className="form-input"
              value={values.venue}
              onChange={handleChange('venue')}
              required
            />
          </FormField>
        </div>

        <div className="grid-2col">
          <FormField label="Start Time" htmlFor="session-start" error={errors.start_time}>
            <input
              id="session-start"
              type="datetime-local"
              className="form-input"
              value={values.start_time}
              onChange={handleChange('start_time')}
              required
            />
          </FormField>

          <FormField label="End Time" htmlFor="session-end" error={errors.end_time}>
            <input
              id="session-end"
              type="datetime-local"
              className="form-input"
              value={values.end_time}
              onChange={handleChange('end_time')}
              required
            />
          </FormField>
        </div>

        {initialSession && (
          <FormField label="Session Status" htmlFor="session-status">
            <select
              id="session-status"
              className="form-select"
              value={values.status}
              onChange={handleChange('status')}
            >
              <option value="scheduled">Scheduled</option>
              <option value="completed">Completed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </FormField>
        )}

        <FormField label="Description" htmlFor="session-description">
          <textarea
            id="session-description"
            rows="2"
            className="form-textarea"
            value={values.description}
            onChange={handleChange('description')}
          />
        </FormField>

        <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" disabled={saving}>
            {saving ? 'Saving...' : initialSession ? 'Save Session' : 'Create Session'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
