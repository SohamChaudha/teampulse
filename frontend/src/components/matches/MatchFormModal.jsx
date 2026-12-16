import { useEffect, useState } from 'react';
import { localInputToUtcIso, toLocalDateTimeInput } from '../../utils/formatters.js';
import { validateMatchForm } from '../../utils/validators.js';
import Button from '../ui/Button.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import FormField from '../ui/FormField.jsx';
import Modal from '../ui/Modal.jsx';

const EMPTY_MATCH = {
  opponent_name: '',
  venue: '',
  start_time: '',
  end_time: '',
  format: 'T20',
  custom_overs: '',
  status: 'scheduled',
  result_type: '',
  team_score: '',
  team_wickets: '',
  opponent_score: '',
  opponent_wickets: '',
  winning_margin: '',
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
        start_time: toLocalDateTimeInput(initialMatch.start_time),
        end_time: toLocalDateTimeInput(initialMatch.end_time),
        format: initialMatch.format || 'T20',
        custom_overs: initialMatch.custom_overs ?? '',
        status: initialMatch.status || 'scheduled',
        result_type: initialMatch.result_type || '',
        team_score: initialMatch.team_score ?? '',
        team_wickets: initialMatch.team_wickets ?? '',
        opponent_score: initialMatch.opponent_score ?? '',
        opponent_wickets: initialMatch.opponent_wickets ?? '',
        winning_margin: initialMatch.winning_margin || '',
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
      const payload = {
        opponent_name: values.opponent_name.trim(),
        venue: values.venue.trim(),
        start_time: localInputToUtcIso(values.start_time),
        end_time: localInputToUtcIso(values.end_time),
        format: values.format,
        custom_overs: values.format === 'Custom' ? Number(values.custom_overs) : null,
        notes: values.notes.trim() || null,
      };
      if (initialMatch) {
        payload.status = values.status;
        if (values.status === 'completed') {
          payload.result_type = values.result_type || null;
          payload.winning_margin = values.winning_margin.trim() || null;
          if (values.format !== 'Test') {
            if (values.team_score !== '') payload.team_score = Number(values.team_score);
            if (values.team_wickets !== '') payload.team_wickets = Number(values.team_wickets);
            if (values.opponent_score !== '') payload.opponent_score = Number(values.opponent_score);
            if (values.opponent_wickets !== '') payload.opponent_wickets = Number(values.opponent_wickets);
          }
        }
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
              <option value="T10">T10</option>
              <option value="T20">T20</option>
              <option value="ODI">ODI</option>
              <option value="Test">Test</option>
              <option value="Custom">Custom</option>
            </select>
          </FormField>
        </div>

        {values.format === 'Custom' && (
          <FormField label="Custom Overs (1–100)" htmlFor="match-custom-overs" error={errors.custom_overs}>
            <input
              id="match-custom-overs"
              type="number"
              min="1"
              max="100"
              className="form-input"
              value={values.custom_overs}
              onChange={handleChange('custom_overs')}
            />
          </FormField>
        )}

        <div className="grid-2col">
          <FormField label="Start Time" htmlFor="match-start-time" error={errors.start_time}>
            <input
              id="match-start-time"
              type="datetime-local"
              className="form-input"
              value={values.start_time}
              onChange={handleChange('start_time')}
              required
            />
          </FormField>

          <FormField label="End Time" htmlFor="match-end-time" error={errors.end_time}>
            <input
              id="match-end-time"
              type="datetime-local"
              className="form-input"
              value={values.end_time}
              onChange={handleChange('end_time')}
              required
            />
          </FormField>
        </div>

        {initialMatch && (
          <FormField label="Status" htmlFor="match-status">
            <select
              id="match-status"
              className="form-select"
              value={values.status}
              onChange={handleChange('status')}
            >
              <option value="scheduled">Scheduled</option>
              <option value="in_progress">In Progress</option>
              <option value="completed">Completed</option>
              <option value="postponed">Postponed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </FormField>
        )}

        {values.status === 'completed' && (
          <>
            <div className="grid-2col">
              <FormField label="Result" htmlFor="match-result" error={errors.result_type}>
                <select
                  id="match-result"
                  className="form-select"
                  value={values.result_type}
                  onChange={handleChange('result_type')}
                >
                  <option value="">Select Result</option>
                  <option value="win">Win</option>
                  <option value="loss">Loss</option>
                  <option value="draw">Draw</option>
                  <option value="tie">Tie</option>
                  <option value="no_result">No Result</option>
                </select>
              </FormField>

              <FormField label="Winning Margin" htmlFor="match-margin">
                <input
                  id="match-margin"
                  className="form-input"
                  placeholder="e.g. 14 runs / 5 wickets"
                  value={values.winning_margin}
                  onChange={handleChange('winning_margin')}
                />
              </FormField>
            </div>

            {values.format === 'Test' ? (
              <p style={{ fontSize: '0.85rem', color: 'var(--color-text-muted)' }}>
                Multi-innings Test match numeric scoring is restricted in Phase 4; record outcome via Result Type &amp; Notes.
              </p>
            ) : (
              <div className="grid-2col">
                <FormField label="Team Runs" htmlFor="match-team-score">
                  <input
                    id="match-team-score"
                    type="number"
                    min="0"
                    className="form-input"
                    value={values.team_score}
                    onChange={handleChange('team_score')}
                  />
                </FormField>
                <FormField label="Team Wickets" htmlFor="match-team-wickets">
                  <input
                    id="match-team-wickets"
                    type="number"
                    min="0"
                    max="10"
                    className="form-input"
                    value={values.team_wickets}
                    onChange={handleChange('team_wickets')}
                  />
                </FormField>
                <FormField label="Opponent Runs" htmlFor="match-opp-score">
                  <input
                    id="match-opp-score"
                    type="number"
                    min="0"
                    className="form-input"
                    value={values.opponent_score}
                    onChange={handleChange('opponent_score')}
                  />
                </FormField>
                <FormField label="Opponent Wickets" htmlFor="match-opp-wickets">
                  <input
                    id="match-opp-wickets"
                    type="number"
                    min="0"
                    max="10"
                    className="form-input"
                    value={values.opponent_wickets}
                    onChange={handleChange('opponent_wickets')}
                  />
                </FormField>
              </div>
            )}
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
