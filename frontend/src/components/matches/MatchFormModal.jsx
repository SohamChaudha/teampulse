import { useEffect, useState } from 'react';
import { validateMatchForm } from '../../utils/validators.js';
import Button from '../ui/Button.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import FormField from '../ui/FormField.jsx';
import Modal from '../ui/Modal.jsx';

const EMPTY_MATCH = {
  opponent_name: '',
  venue: '',
  match_date: '',
  format: 'T20',
  status: 'scheduled',
  result: '',
  team_score: '',
  opponent_score: '',
  notes: '',
};

export default function MatchFormModal({ isOpen, initialMatch, onClose, onSubmit }) {
  const [values, setValues] = useState(EMPTY_MATCH);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (initialMatch) {
      setValues({
        opponent_name: initialMatch.opponent_name || '',
        venue: initialMatch.venue || '',
        match_date: initialMatch.match_date ? String(initialMatch.match_date).slice(0, 16) : '',
        format: initialMatch.format || 'T20',
        status: initialMatch.status || 'scheduled',
        result: initialMatch.result || '',
        team_score: initialMatch.team_score || '',
        opponent_score: initialMatch.opponent_score || '',
        notes: initialMatch.notes || '',
      });
    } else {
      setValues(EMPTY_MATCH);
    }
    setErrors({});
    setSubmitError(null);
  }, [initialMatch, isOpen]);

  const handleChange = (field) => (e) => {
    setValues((prev) => ({ ...prev, [field]: e.target.value }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const validationErrors = validateMatchForm(values);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      return;
    }

    setErrors({});
    setSubmitError(null);
    setSaving(true);
    try {
      await onSubmit({
        opponent_name: values.opponent_name.trim(),
        venue: values.venue.trim(),
        match_date: values.match_date,
        format: values.format,
        status: values.status,
        result: values.result || null,
        team_score: values.team_score.trim() || null,
        opponent_score: values.opponent_score.trim() || null,
        notes: values.notes.trim() || null,
      });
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
      title={initialMatch ? `Update Match vs ${initialMatch.opponent_name}` : 'Schedule Cricket Match'}
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} noValidate>
        {submitError && (
          <div style={{ marginBottom: 'var(--space-4)' }}>
            <ErrorBanner error={submitError} pendingPhase="Phase 4" pendingFeature="Match scheduling" />
          </div>
        )}

        <FormField label="Opponent Team" htmlFor="match-opponent" error={errors.opponent_name}>
          <input
            id="match-opponent"
            className="form-input"
            value={values.opponent_name}
            onChange={handleChange('opponent_name')}
            required
          />
        </FormField>

        <div className="grid-2col">
          <FormField label="Venue" htmlFor="match-venue" error={errors.venue}>
            <input
              id="match-venue"
              className="form-input"
              value={values.venue}
              onChange={handleChange('venue')}
              required
            />
          </FormField>

          <FormField label="Format" htmlFor="match-format" error={errors.format}>
            <select
              id="match-format"
              className="form-select"
              value={values.format}
              onChange={handleChange('format')}
            >
              <option value="T20">T20</option>
              <option value="ODI">ODI</option>
              <option value="Test">Test</option>
              <option value="Practice">Practice</option>
            </select>
          </FormField>
        </div>

        <div className="grid-2col">
          <FormField label="Match Date & Time" htmlFor="match-date" error={errors.match_date}>
            <input
              id="match-date"
              type="datetime-local"
              className="form-input"
              value={values.match_date}
              onChange={handleChange('match_date')}
              required
            />
          </FormField>

          <FormField label="Status" htmlFor="match-status">
            <select
              id="match-status"
              className="form-select"
              value={values.status}
              onChange={handleChange('status')}
            >
              <option value="scheduled">Scheduled</option>
              <option value="completed">Completed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </FormField>
        </div>

        {values.status === 'completed' && (
          <>
            <FormField label="Result" htmlFor="match-result">
              <select
                id="match-result"
                className="form-select"
                value={values.result}
                onChange={handleChange('result')}
              >
                <option value="">Select Result</option>
                <option value="won">Won</option>
                <option value="lost">Lost</option>
                <option value="draw">Draw</option>
                <option value="no_result">No Result</option>
              </select>
            </FormField>
            <div className="grid-2col">
              <FormField label="Team Score" htmlFor="match-team-score">
                <input
                  id="match-team-score"
                  className="form-input"
                  placeholder="e.g. 176/4 (20.0)"
                  value={values.team_score}
                  onChange={handleChange('team_score')}
                />
              </FormField>
              <FormField label="Opponent Score" htmlFor="match-opp-score">
                <input
                  id="match-opp-score"
                  className="form-input"
                  placeholder="e.g. 162/8 (20.0)"
                  value={values.opponent_score}
                  onChange={handleChange('opponent_score')}
                />
              </FormField>
            </div>
          </>
        )}

        <FormField label="Match Notes" htmlFor="match-notes">
          <textarea
            id="match-notes"
            rows="2"
            className="form-textarea"
            value={values.notes}
            onChange={handleChange('notes')}
          />
        </FormField>

        <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" disabled={saving}>
            {saving ? 'Saving...' : initialMatch ? 'Update Match' : 'Schedule Match'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
