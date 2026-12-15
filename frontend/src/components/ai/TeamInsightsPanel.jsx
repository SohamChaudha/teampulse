import { useState } from 'react';
import { Send } from 'lucide-react';
import Button from '../ui/Button.jsx';
import Card from '../ui/Card.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import FormField from '../ui/FormField.jsx';

export default function TeamInsightsPanel({ teamId, canTrigger, onQueryInsights }) {
  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [insightResult, setInsightResult] = useState(null);

  if (!canTrigger) {
    return null;
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!teamId || !question.trim()) return;

    setLoading(true);
    setError(null);
    try {
      const response = await onQueryInsights(teamId, { question: question.trim() });
      setInsightResult(response);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card title="Scoped Team Analytics Insights">
      <form onSubmit={handleSubmit} className="stack">
        <FormField label="Ask a team-level cricket analytics question" htmlFor="team-insight-query">
          <textarea
            id="team-insight-query"
            rows="3"
            className="form-textarea"
            maxLength={500}
            placeholder="e.g. Which bowlers have maintained the best economy rate over recent T20 matches?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
        </FormField>

        <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
          <Button type="submit" disabled={!teamId || !question.trim() || loading}>
            <Send size={15} />
            {loading ? 'Querying AI Agent...' : 'Get Team Insights'}
          </Button>
        </div>

        {error && (
          <ErrorBanner
            error={error}
            pendingPhase="Phases 5–6"
            pendingFeature="AI team analytics insights"
          />
        )}

        {insightResult && (
          <div
            style={{
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-md)',
              padding: 'var(--space-4)',
              background: 'var(--color-surface-muted)',
            }}
          >
            <strong>AI Team Insight</strong>
            <p style={{ margin: 'var(--space-2) 0 0' }}>
              {insightResult.summary || insightResult.answer || JSON.stringify(insightResult)}
            </p>
          </div>
        )}
      </form>
    </Card>
  );
}
