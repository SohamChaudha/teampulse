import { Bot, CheckCircle2, Save, Sparkles } from 'lucide-react';
import { formatDateTime } from '../../utils/formatters.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';
import Card from '../ui/Card.jsx';
import EmptyState from '../ui/EmptyState.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import LoadingSpinner from '../ui/LoadingSpinner.jsx';

const SUFFICIENCY_VARIANT = {
  sufficient: 'success',
  low_confidence: 'warning',
  insufficient: 'danger',
};

export default function PlayerAnalysisPanel({
  players = [],
  selectedPlayerId,
  onSelectPlayer,
  recommendations = [],
  latestAnalysis = null,
  planScope = 'weekly',
  onChangePlanScope,
  matchFormat = '',
  onChangeMatchFormat,
  coachObjectives = '',
  onChangeCoachObjectives,
  loading,
  analyzing,
  savingDraft = false,
  error,
  canTrigger,
  canSelectOtherPlayers,
  onAnalyze,
  onSaveDraft,
  onApprovePlan,
}) {
  const assessment = latestAnalysis?.assessment || null;
  const draft = latestAnalysis?.draft_recommendation || null;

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
            style={{ flex: '1 1 220px', maxWidth: '320px' }}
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

          {canTrigger && onChangePlanScope && (
            <select
              className="form-select"
              style={{ width: 'auto', minWidth: '140px' }}
              value={planScope}
              onChange={(e) => onChangePlanScope(e.target.value)}
              aria-label="Training plan duration scope"
            >
              <option value="single_session">Single Session (1d)</option>
              <option value="weekly">Weekly Plan (7d)</option>
              <option value="custom">Custom Block (14d)</option>
            </select>
          )}

          {canTrigger && onChangeMatchFormat && (
            <select
              className="form-select"
              style={{ width: 'auto', minWidth: '120px' }}
              value={matchFormat}
              onChange={(e) => onChangeMatchFormat(e.target.value)}
              aria-label="Analysis match format filter"
            >
              <option value="">Auto Format</option>
              <option value="T10">T10</option>
              <option value="T20">T20</option>
              <option value="ODI">ODI</option>
              <option value="Custom">Custom</option>
            </select>
          )}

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

        {canTrigger && onChangeCoachObjectives && (
          <input
            type="text"
            className="form-input"
            maxLength={300}
            placeholder="Optional coaching focus (e.g. Middle-overs strike rotation or death bowling accuracy)"
            value={coachObjectives}
            onChange={(e) => onChangeCoachObjectives(e.target.value)}
            aria-label="Coach training objectives"
          />
        )}

        {error && (
          <ErrorBanner
            error={error}
            pendingPhase="Phases 5–6"
            pendingFeature="AI player performance analysis and recommendations"
          />
        )}

        {assessment && (
          <div
            style={{
              border: '1px solid var(--color-primary)',
              borderRadius: 'var(--radius-md)',
              padding: 'var(--space-4)',
              background: 'var(--color-surface-muted)',
            }}
          >
            <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 'var(--space-2)' }}>
              <strong>
                Evidence Assessment: {assessment.full_name} ({assessment.evaluated_format || 'N/A'})
              </strong>
              <div className="row-wrap">
                <Badge variant={SUFFICIENCY_VARIANT[assessment.overall_sufficiency] || 'neutral'}>
                  {assessment.overall_sufficiency}
                </Badge>
                <Badge variant="info">{assessment.narrative_source}</Badge>
              </div>
            </div>

            {assessment.insufficient_data_reason && (
              <div className="alert alert-warning" style={{ fontSize: '0.85rem', marginBottom: 'var(--space-2)' }}>
                {assessment.insufficient_data_reason}
              </div>
            )}

            <p style={{ marginBottom: 'var(--space-3)' }}>{assessment.coaching_narrative}</p>

            {Array.isArray(assessment.strengths) && assessment.strengths.length > 0 && (
              <div style={{ marginBottom: 'var(--space-2)' }}>
                <strong>Strengths:</strong>
                <ul style={{ margin: '4px 0 0 20px' }}>
                  {assessment.strengths.map((s) => (
                    <li key={s.finding_id}>
                      <strong>{s.title}:</strong> {s.measured_facts} — {s.suggested_improvement_area}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {Array.isArray(assessment.weaknesses) && assessment.weaknesses.length > 0 && (
              <div style={{ marginBottom: 'var(--space-3)' }}>
                <strong>Areas to Improve:</strong>
                <ul style={{ margin: '4px 0 0 20px' }}>
                  {assessment.weaknesses.map((w) => (
                    <li key={w.finding_id}>
                      <strong>{w.title}:</strong> {w.measured_facts} — {w.suggested_improvement_area}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {draft && (
              <div
                style={{
                  borderTop: '1px solid var(--color-border)',
                  paddingTop: 'var(--space-3)',
                  marginTop: 'var(--space-2)',
                }}
              >
                <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 'var(--space-2)' }}>
                  <div>
                    <strong>Draft Recommendation: {draft.title}</strong>
                    <div className="muted" style={{ fontSize: '0.82rem' }}>
                      {draft.objectives}
                    </div>
                  </div>
                  {canTrigger && onSaveDraft && (
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={savingDraft}
                      onClick={() => onSaveDraft(draft)}
                    >
                      <Save size={14} />
                      {savingDraft ? 'Saving Draft...' : 'Save as Draft Plan'}
                    </Button>
                  )}
                </div>

                {draft.injury_caution && (
                  <div className="alert alert-warning" style={{ fontSize: '0.83rem', marginBottom: 'var(--space-2)' }}>
                    Injury Caution: Only low-intensity recovery activities are permitted until medical/coach clearance.
                  </div>
                )}

                <ul style={{ margin: '4px 0 0 20px', fontSize: '0.88rem' }}>
                  {(draft.activities || []).map((act, idx) => (
                    <li key={idx}>
                      <strong>{act.drill_name}</strong> ({act.training_type}, {act.duration_minutes}m, {act.intensity}):{' '}
                      {act.drill_description}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {loading && <LoadingSpinner label="Loading saved training plans..." />}

        {!loading && !error && recommendations.length === 0 && (
          <EmptyState
            title="No Saved AI Recommendations"
            description={
              canTrigger
                ? 'Run an AI analysis above or ask the AI Coach to prepare and confirm a personalized training plan.'
                : 'No saved training plans or recommendations exist for your profile yet.'
            }
          />
        )}

        {recommendations.map((rec) => {
          const isPhase6Plan = Boolean(rec.plan_id);
          const key = rec.plan_id || rec.recommendation_id;
          const title = rec.title || rec.focus_timeframe || 'Training Plan';
          const summaryText = rec.objectives || rec.analysis_summary;
          const drills = rec.activities || rec.drills || [];
          const snapshotStrengths = rec.evidence_snapshot?.strengths || rec.strengths || [];
          const snapshotWeaknesses = rec.evidence_snapshot?.weaknesses || rec.weaknesses || [];

          return (
            <div
              key={key}
              style={{
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-md)',
                padding: 'var(--space-4)',
              }}
            >
              <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 'var(--space-2)' }}>
                <div className="row-wrap">
                  <strong>{title}</strong>
                  {isPhase6Plan && (
                    <>
                      <Badge variant={rec.status === 'approved' || rec.status === 'active' ? 'success' : 'warning'}>
                        {rec.status}
                      </Badge>
                      <Badge variant="neutral">v{rec.version ?? 1}</Badge>
                    </>
                  )}
                </div>
                <span style={{ fontSize: '0.8rem', color: 'var(--color-text-muted)' }}>
                  {rec.source || rec.model_used || 'Phase 6'} • {formatDateTime(rec.updated_at || rec.created_at)}
                </span>
              </div>

              <p style={{ marginBottom: 'var(--space-3)' }}>{summaryText}</p>

              {Array.isArray(snapshotStrengths) && snapshotStrengths.length > 0 && (
                <div style={{ marginBottom: 'var(--space-2)' }}>
                  <strong>Strengths:</strong>
                  <ul style={{ margin: '4px 0 0 20px' }}>
                    {snapshotStrengths.map((item, idx) => (
                      <li key={idx}>{typeof item === 'string' ? item : `${item.title}: ${item.measured_facts}`}</li>
                    ))}
                  </ul>
                </div>
              )}

              {Array.isArray(snapshotWeaknesses) && snapshotWeaknesses.length > 0 && (
                <div style={{ marginBottom: 'var(--space-2)' }}>
                  <strong>Areas to Improve:</strong>
                  <ul style={{ margin: '4px 0 0 20px' }}>
                    {snapshotWeaknesses.map((item, idx) => (
                      <li key={idx}>{typeof item === 'string' ? item : `${item.title}: ${item.measured_facts}`}</li>
                    ))}
                  </ul>
                </div>
              )}

              {Array.isArray(drills) && drills.length > 0 && (
                <div>
                  <strong>Recommended Drills:</strong>
                  <ul style={{ margin: '4px 0 0 20px' }}>
                    {drills.map((drill, idx) => (
                      <li key={idx}>
                        {typeof drill === 'string'
                          ? drill
                          : `${drill.drill_name || drill.name || drill.title || 'Drill'}${
                              drill.duration_minutes ? ` (${drill.duration_minutes}m)` : ''
                            }: ${drill.drill_description || drill.description || ''}`}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {isPhase6Plan && canTrigger && rec.status === 'draft' && onApprovePlan && (
                <div className="row-wrap" style={{ justifyContent: 'flex-end', marginTop: 'var(--space-3)' }}>
                  <Button size="sm" variant="primary" onClick={() => onApprovePlan(rec.plan_id)}>
                    <CheckCircle2 size={14} /> Approve Plan
                  </Button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </Card>
  );
}
