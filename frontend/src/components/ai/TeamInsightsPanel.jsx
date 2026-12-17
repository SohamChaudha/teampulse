import { useState } from 'react';
import { Send } from 'lucide-react';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';
import Card from '../ui/Card.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import FormField from '../ui/FormField.jsx';

export default function TeamInsightsPanel({ teamId, canTrigger, onQueryInsights }) {
  const [question, setQuestion] = useState('');
  const [matchFormat, setMatchFormat] = useState('');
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
      const payload = { question: question.trim() };
      if (matchFormat) payload.match_format = matchFormat;
      const response = await onQueryInsights(teamId, payload);
      setInsightResult(response);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  };

  const analysis = insightResult?.analysis || null;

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

        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <select
            className="form-select"
            style={{ width: 'auto', minWidth: '140px' }}
            value={matchFormat}
            onChange={(e) => setMatchFormat(e.target.value)}
            aria-label="Team insights format filter"
          >
            <option value="">Auto Format</option>
            <option value="T10">T10</option>
            <option value="T20">T20</option>
            <option value="ODI">ODI</option>
            <option value="Custom">Custom</option>
          </select>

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
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <strong>AI Team Insight</strong>
              {insightResult.generation_source && (
                <Badge variant={insightResult.generation_source === 'gemini' ? 'info' : 'neutral'}>
                  {insightResult.generation_source}
                </Badge>
              )}
            </div>
            <p style={{ margin: 'var(--space-2) 0 0' }}>
              {insightResult.summary || insightResult.answer || JSON.stringify(insightResult)}
            </p>

            {analysis && (
              <div className="stack" style={{ marginTop: 'var(--space-3)', fontSize: '0.88rem' }}>
                <div className="row-wrap">
                  <Badge variant="info">{analysis.evaluated_format || 'N/A'}</Badge>
                  <span>Matches: <strong>{analysis.matches_analyzed ?? 0}</strong></span>
                  <span>
                    Record: <strong>{analysis.outcomes?.won ?? 0}W - {analysis.outcomes?.lost ?? 0}L</strong>
                  </span>
                </div>
                {Array.isArray(analysis.team_strengths) && analysis.team_strengths.length > 0 && (
                  <div>
                    <strong>Observed Strengths:</strong>{' '}
                    {analysis.team_strengths.join(' ')}
                  </div>
                )}
                {Array.isArray(analysis.improvement_areas) && analysis.improvement_areas.length > 0 && (
                  <div>
                    <strong>Improvement Areas:</strong>{' '}
                    {analysis.improvement_areas.join(' ')}
                  </div>
                )}
                {Array.isArray(analysis.coaching_recommendations) && analysis.coaching_recommendations.length > 0 && (
                  <div>
                    <strong>Coaching Recommendations:</strong>{' '}
                    {analysis.coaching_recommendations.join(' ')}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </form>
    </Card>
  );
}
