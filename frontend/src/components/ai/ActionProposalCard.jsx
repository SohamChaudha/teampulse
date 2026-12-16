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
  const isMatch = action.action_type === 'schedule_match';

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
          <Badge variant="info">{isMatch ? 'Match Proposal' : 'Training Proposal'}</Badge>
          <Badge variant={STATUS_BADGE_MAP[action.status] || 'neutral'}>{action.status}</Badge>
        </div>
        <span className="muted" style={{ fontSize: '0.78rem' }}>
          <Clock size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
          Expires {formatDateTime(action.expires_at)}
        </span>
      </div>

      <p style={{ margin: '0 0 var(--space-2)', fontWeight: 600 }}>{action.summary}</p>

      <div className="grid-2col" style={{ fontSize: '0.85rem', marginBottom: 'var(--space-2)' }}>
        {isMatch ? (
          <>
            <div>Opponent: {payload.opponent_name || 'N/A'}</div>
            <div>Format: {payload.format || 'N/A'}</div>
          </>
        ) : (
          <>
            <div>Title: {payload.title || 'N/A'}</div>
            <div>Type: {payload.training_type || 'N/A'}</div>
          </>
        )}
        <div>Venue: {payload.venue || 'N/A'}</div>
        <div>
          Window: {formatDateTime(payload.start_time)} – {formatDateTime(payload.end_time)}
        </div>
      </div>

      {action.error_message && (
        <div className="alert alert-danger" style={{ marginBottom: 'var(--space-2)', fontSize: '0.85rem' }}>
          {action.error_message}
        </div>
      )}

      {action.status === 'confirmed' && action.result && (
        <div className="alert alert-success" style={{ marginBottom: 0, fontSize: '0.85rem' }}>
          Saved in TeamPulse ({action.result.match_id ? `Match ID: ${action.result.match_id}` : `Session ID: ${action.result.session_id}`}).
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
