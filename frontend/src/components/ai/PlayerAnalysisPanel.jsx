import { Bot, Sparkles } from 'lucide-react';
import { formatDateTime } from '../../utils/formatters.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';
import Card from '../ui/Card.jsx';
import EmptyState from '../ui/EmptyState.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import LoadingSpinner from '../ui/LoadingSpinner.jsx';

export default function PlayerAnalysisPanel({
  players = [],
  selectedPlayerId,
  onSelectPlayer,
  recommendations = [],
  loading,
  analyzing,
  error,
  canTrigger,
  canSelectOtherPlayers,
  onAnalyze,
}) {
  return (
    <Card
      title="Player Performance Analysis & Training Plans"
      actions={
        <Badge variant="info">
          <Bot size={13} /> Google ADK + Gemini
        </Badge>
      }
    >
      <div className="stack">
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <select
            className="form-select"
            style={{ flex: '1 1 240px', maxWidth: '360px' }}
            value={selectedPlayerId}
            onChange={(e) => onSelectPlayer(e.target.value)}
            disabled={!canSelectOtherPlayers}
            aria-label="Select player for AI recommendations"
          >
            {players.length === 0 ? (
              <option value="">No squad players available</option>
            ) : (
              players.map((p) => (
                <option key={p.player_id} value={p.player_id}>
                  {p.full_name} ({p.playing_role})
                </option>
              ))
            )}
          </select>

          {canTrigger && (
            <Button
              onClick={() => onAnalyze(selectedPlayerId)}
              disabled={!selectedPlayerId || analyzing}
            >
              <Sparkles size={16} />
              {analyzing ? 'Generating Analysis...' : 'Analyze Player'}
            </Button>
          )}
        </div>

        {error && (
          <ErrorBanner
            error={error}
            pendingPhase="Phases 5–6"
            pendingFeature="AI player performance analysis and recommendations"
          />
        )}

        {loading && <LoadingSpinner label="Loading AI recommendations..." />}

        {!loading && !error && recommendations.length === 0 && (
          <EmptyState
            title="No Saved AI Recommendations"
            description={
              canTrigger
                ? 'Run an AI analysis once the Phase 5–6 Google ADK backend is active to generate personalized cricket drills.'
                : 'No AI training recommendations have been generated for your profile yet.'
            }
          />
        )}

        {recommendations.map((rec) => (
          <div
            key={rec.recommendation_id}
            style={{
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-md)',
              padding: 'var(--space-4)',
            }}
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 'var(--space-2)' }}>
              <strong>{rec.focus_timeframe || 'Training Plan'}</strong>
              <span style={{ fontSize: '0.8rem', color: 'var(--color-text-muted)' }}>
                {rec.model_used || 'Gemini'} • {formatDateTime(rec.created_at)}
              </span>
            </div>

            <p style={{ marginBottom: 'var(--space-3)' }}>{rec.analysis_summary}</p>

            {Array.isArray(rec.strengths) && rec.strengths.length > 0 && (
              <div style={{ marginBottom: 'var(--space-2)' }}>
                <strong>Strengths:</strong>
                <ul style={{ margin: '4px 0 0 20px' }}>
                  {rec.strengths.map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>
            )}

            {Array.isArray(rec.weaknesses) && rec.weaknesses.length > 0 && (
              <div style={{ marginBottom: 'var(--space-2)' }}>
                <strong>Areas to Improve:</strong>
                <ul style={{ margin: '4px 0 0 20px' }}>
                  {rec.weaknesses.map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>
            )}

            {Array.isArray(rec.drills) && rec.drills.length > 0 && (
              <div>
                <strong>Recommended Drills:</strong>
                <ul style={{ margin: '4px 0 0 20px' }}>
                  {rec.drills.map((drill, idx) => (
                    <li key={idx}>
                      {typeof drill === 'string'
                        ? drill
                        : `${drill.name || drill.title || 'Drill'}${drill.description ? `: ${drill.description}` : ''}`}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}
