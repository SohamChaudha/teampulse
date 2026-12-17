import { CheckCircle2, Clock, XCircle } from 'lucide-react';
import { formatDateTime } from '../../utils/formatters.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';

const STATUS_BADGE_MAP = {
  pending: 'warning',
  executing: 'info',
  confirmed: 'success',
  rejected: 'neutral',
  expired: 'danger',
  failed: 'danger',
};

const ACTION_BADGE_LABELS = {
  schedule_match: 'Match Proposal',
  schedule_training: 'Training Proposal',
  save_training_plan: 'Save Plan Proposal',
  approve_training_plan: 'Approve Plan Proposal',
  schedule_training_plan: 'Schedule Plan Session',
};

function renderProposalDetails(actionType, payload) {
  if (actionType === 'schedule_match') {
    return (
      <>
        <div>Opponent: {payload.opponent_name || 'N/A'}</div>
        <div>Format: {payload.format || 'N/A'}</div>
        <div>Venue: {payload.venue || 'N/A'}</div>
        <div>
          Window: {formatDateTime(payload.start_time)} – {formatDateTime(payload.end_time)}
        </div>
      </>
    );
  }
  if (actionType === 'save_training_plan') {
    return (
      <>
        <div>Plan: {payload.title || 'Draft Plan'}</div>
        <div>Player: {payload.full_name || payload.player_id || 'N/A'}</div>
        <div>Scope: {payload.plan_scope || 'weekly'} ({payload.duration_days ?? 7}d)</div>
        <div>Activities: {Array.isArray(payload.activities) ? payload.activities.length : 0}</div>
      </>
    );
  }
  if (actionType === 'approve_training_plan') {
    return (
      <>
        <div>Plan ID: {payload.plan_id || 'N/A'}</div>
        <div>Version: v{payload.version ?? 1}</div>
      </>
    );
  }
  if (actionType === 'schedule_training_plan') {
    const sched = payload.schedule || {};
    return (
      <>
        <div>Plan ID: {payload.plan_id || 'N/A'}</div>
        <div>Activity Index: #{(sched.activity_index ?? 0) + 1}</div>
        <div>Venue: {sched.venue || 'N/A'}</div>
        <div>
          Window: {formatDateTime(sched.start_time)} – {formatDateTime(sched.end_time)}
        </div>
      </>
    );
  }
  return (
    <>
      <div>Title: {payload.title || 'N/A'}</div>
      <div>Type: {payload.training_type || 'N/A'}</div>
      <div>Venue: {payload.venue || 'N/A'}</div>
      <div>
        Window: {formatDateTime(payload.start_time)} – {formatDateTime(payload.end_time)}
      </div>
    </>
  );
}

function formatConfirmedMessage(actionType, result) {
  if (!result) return null;
  if (result.match_id) return `Saved in TeamPulse (Match ID: ${result.match_id}).`;
  if (result.session?.session_id) return `Saved in TeamPulse (Session ID: ${result.session.session_id}).`;
  if (result.session_id) return `Saved in TeamPulse (Session ID: ${result.session_id}).`;
  if (actionType === 'approve_training_plan' && result.plan_id) {
    return `Approved in TeamPulse (Plan ID: ${result.plan_id}).`;
  }
  if (result.plan_id) return `Saved in TeamPulse (Plan ID: ${result.plan_id}).`;
  return 'Saved in TeamPulse.';
}

export default function ActionProposalCard({
  action,
  busyActionId,
  onConfirm,
  onReject,
  canResolve = true,
}) {
  if (!action) return null;

  const isBusy = busyActionId === action.action_id;
  const isPending = action.status === 'pending';
  const payload = action.payload || {};
  const actionLabel = ACTION_BADGE_LABELS[action.action_type] || 'Training Proposal';
  const confirmedText = formatConfirmedMessage(action.action_type, action.result);

  return (
    <div
      style={{
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-md)',
        padding: 'var(--space-3)',
        background: 'var(--color-surface)',
        marginTop: 'var(--space-2)',
      }}
      data-testid={`proposal-card-${action.action_id}`}
    >
      <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 'var(--space-2)' }}>
        <div className="row-wrap">
          <Badge variant="info">{actionLabel}</Badge>
          <Badge variant={STATUS_BADGE_MAP[action.status] || 'neutral'}>{action.status}</Badge>
        </div>
        <span className="muted" style={{ fontSize: '0.78rem' }}>
          <Clock size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
          Expires {formatDateTime(action.expires_at)}
        </span>
      </div>

      <p style={{ margin: '0 0 var(--space-2)', fontWeight: 600 }}>{action.summary}</p>

      <div className="grid-2col" style={{ fontSize: '0.85rem', marginBottom: 'var(--space-2)' }}>
        {renderProposalDetails(action.action_type, payload)}
      </div>

      {action.error_message && (
        <div className="alert alert-danger" style={{ marginBottom: 'var(--space-2)', fontSize: '0.85rem' }}>
          {action.error_message}
        </div>
      )}

      {action.status === 'confirmed' && confirmedText && (
        <div className="alert alert-success" style={{ marginBottom: 0, fontSize: '0.85rem' }}>
          {confirmedText}
        </div>
      )}

      {isPending && canResolve && (
        <div className="row-wrap" style={{ justifyContent: 'flex-end', marginTop: 'var(--space-2)' }}>
          <Button
            variant="secondary"
            size="sm"
            disabled={isBusy}
            onClick={() => onReject(action.action_id)}
          >
            <XCircle size={14} />
            {isBusy ? 'Processing...' : 'Reject'}
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={isBusy}
            onClick={() => onConfirm(action.action_id)}
          >
            <CheckCircle2 size={14} />
            {isBusy ? 'Processing...' : 'Confirm & Save'}
          </Button>
        </div>
      )}
    </div>
  );
}
