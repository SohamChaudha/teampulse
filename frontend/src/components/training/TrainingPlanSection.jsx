import { useState } from 'react';
import { CalendarPlus, CheckCircle2, LineChart, XCircle } from 'lucide-react';
import {
  approveTrainingPlan,
  cancelTrainingPlan,
  completeTrainingPlan,
  getTrainingPlanProgress,
  scheduleTrainingPlanActivity,
} from '../../api/trainingApi.js';
import { formatDateTime, formatMetric } from '../../utils/formatters.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';
import Card from '../ui/Card.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';

const PLAN_BADGE = {
  draft: 'warning',
  approved: 'info',
  active: 'success',
  completed: 'success',
  cancelled: 'danger',
};

export default function TrainingPlanSection({ plans = [], allowManage = false, onChanged }) {
  const [busyPlanId, setBusyPlanId] = useState(null);
  const [error, setError] = useState(null);
  const [schedulePlanId, setSchedulePlanId] = useState(null);
  const [scheduleVenue, setScheduleVenue] = useState('Main Academy Nets');
  const [scheduleStart, setScheduleStart] = useState('');
  const [activityIdx, setActivityIdx] = useState(0);
  const [progressMap, setProgressMap] = useState({});

  const runAction = async (planId, fn) => {
    setBusyPlanId(planId);
    setError(null);
    try {
      await fn();
      if (onChanged) await onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setBusyPlanId(null);
    }
  };

  const handleLoadProgress = async (planId) => {
    if (progressMap[planId]) {
      setProgressMap((prev) => {
        const next = { ...prev };
        delete next[planId];
        return next;
      });
      return;
    }
    setBusyPlanId(planId);
    setError(null);
    try {
      const report = await getTrainingPlanProgress(planId);
      setProgressMap((prev) => ({ ...prev, [planId]: report }));
    } catch (err) {
      setError(err);
    } finally {
      setBusyPlanId(null);
    }
  };

  const handleScheduleSubmit = async (e, planId) => {
    e.preventDefault();
    if (!scheduleVenue.trim() || !scheduleStart) return;
    await runAction(planId, async () => {
      await scheduleTrainingPlanActivity(planId, {
        activity_index: Number(activityIdx) || 0,
        venue: scheduleVenue.trim(),
        start_time: new Date(scheduleStart).toISOString(),
      });
      setSchedulePlanId(null);
      setScheduleStart('');
    });
  };

  return (
    <Card title="Training Plans & Progress Tracking">
      <div className="stack">
        {error && (
          <ErrorBanner error={error} pendingPhase="Phase 6" pendingFeature="Training plans" />
        )}

        {plans.length === 0 ? (
          <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>
            No saved training plans yet. Generate and confirm a draft from AI Coach to track progress here.
          </p>
        ) : (
          plans.map((plan) => {
            const busy = busyPlanId === plan.plan_id;
            const progress = progressMap[plan.plan_id];
            const canSchedule = plan.status === 'approved' || plan.status === 'active';

            return (
              <div
                key={plan.plan_id}
                style={{
                  border: '1px solid var(--color-border)',
                  borderRadius: 'var(--radius-md)',
                  padding: 'var(--space-3)',
                  background: 'var(--color-surface)',
                }}
              >
                <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 'var(--space-2)' }}>
                  <div className="row-wrap">
                    <strong>{plan.title}</strong>
                    <Badge variant={PLAN_BADGE[plan.status] || 'neutral'}>{plan.status}</Badge>
                    <Badge variant="neutral">v{plan.version ?? 1}</Badge>
                    <Badge variant="info">{plan.plan_scope} ({plan.duration_days}d)</Badge>
                  </div>
                  <span className="muted" style={{ fontSize: '0.8rem' }}>
                    Linked sessions: {plan.linked_session_ids?.length ?? 0}
                  </span>
                </div>

                <p style={{ margin: '0 0 var(--space-2)', fontSize: '0.9rem' }}>{plan.objectives}</p>

                <div className="row-wrap" style={{ gap: 'var(--space-2)' }}>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => handleLoadProgress(plan.plan_id)}
                  >
                    <LineChart size={14} />
                    {progress ? 'Hide Progress' : 'View Progress'}
                  </Button>

                  {allowManage && plan.status === 'draft' && (
                    <Button
                      size="sm"
                      disabled={busy}
                      onClick={() => runAction(plan.plan_id, () => approveTrainingPlan(plan.plan_id))}
                    >
                      <CheckCircle2 size={14} /> Approve
                    </Button>
                  )}

                  {allowManage && canSchedule && (
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy}
                      onClick={() =>
                        setSchedulePlanId((prev) => (prev === plan.plan_id ? null : plan.plan_id))
                      }
                    >
                      <CalendarPlus size={14} /> Schedule Session
                    </Button>
                  )}

                  {allowManage && canSchedule && (
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy}
                      onClick={() => runAction(plan.plan_id, () => completeTrainingPlan(plan.plan_id))}
                    >
                      Mark Completed
                    </Button>
                  )}

                  {allowManage && ['draft', 'approved', 'active'].includes(plan.status) && (
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy}
                      onClick={() => runAction(plan.plan_id, () => cancelTrainingPlan(plan.plan_id))}
                    >
                      <XCircle size={14} /> Cancel
                    </Button>
                  )}
                </div>

                {schedulePlanId === plan.plan_id && (
                  <form
                    onSubmit={(e) => handleScheduleSubmit(e, plan.plan_id)}
                    className="row-wrap"
                    style={{
                      marginTop: 'var(--space-3)',
                      padding: 'var(--space-3)',
                      borderRadius: 'var(--radius-sm)',
                      background: 'var(--color-surface-muted)',
                    }}
                  >
                    <select
                      className="form-select"
                      style={{ width: 'auto', minWidth: '180px' }}
                      value={activityIdx}
                      onChange={(e) => setActivityIdx(e.target.value)}
                      aria-label="Activity to schedule"
                    >
                      {(plan.activities || []).map((act, idx) => (
                        <option key={idx} value={idx}>
                          #{idx + 1}: {act.drill_name} ({act.duration_minutes}m)
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      className="form-input"
                      style={{ width: 'auto', minWidth: '160px' }}
                      value={scheduleVenue}
                      onChange={(e) => setScheduleVenue(e.target.value)}
                      placeholder="Venue"
                      required
                    />
                    <input
                      type="datetime-local"
                      className="form-input"
                      style={{ width: 'auto' }}
                      value={scheduleStart}
                      onChange={(e) => setScheduleStart(e.target.value)}
                      aria-label="Scheduled start time"
                      required
                    />
                    <Button type="submit" size="sm" disabled={busy}>
                      Confirm Schedule
                    </Button>
                  </form>
                )}

                {progress && (
                  <div
                    className="stack"
                    style={{
                      marginTop: 'var(--space-3)',
                      padding: 'var(--space-3)',
                      borderRadius: 'var(--radius-sm)',
                      background: 'var(--color-surface-muted)',
                      fontSize: '0.86rem',
                    }}
                  >
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <strong>Progress Evaluation (Anchored {formatDateTime(progress.plan_anchor_time)})</strong>
                      <Badge variant={progress.overall_insufficient_data ? 'warning' : 'success'}>
                        {progress.overall_insufficient_data ? 'Insufficient Post-Plan Sample' : 'Delta Evaluated'}
                      </Badge>
                    </div>

                    {(progress.player_progress || []).map((pp) => (
                      <div key={pp.player_id} className="stack" style={{ gap: 'var(--space-1)' }}>
                        <div>
                          <strong>{pp.full_name}</strong>: Post-plan matches={pp.post_plan_matches} • Linked sessions
                          completed={pp.training_execution?.linked_sessions_completed ?? 0}/
                          {pp.training_execution?.linked_sessions_total ?? 0} • Attendance:{' '}
                          {pp.training_execution?.attendance_percentage != null
                            ? `${formatMetric(pp.training_execution.attendance_percentage)}%`
                            : 'N/A'}
                        </div>
                        <ul style={{ margin: '2px 0 0 18px' }}>
                          {(pp.metric_deltas || []).map((d) => (
                            <li key={d.metric_name}>
                              <strong>{d.metric_name}:</strong> {d.note} ({d.direction})
                            </li>
                          ))}
                        </ul>
                      </div>
                    ))}

                    {Array.isArray(progress.disclaimers) && progress.disclaimers.length > 0 && (
                      <div className="muted" style={{ fontSize: '0.78rem' }}>
                        {progress.disclaimers.join(' ')}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </Card>
  );
}
