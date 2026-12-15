import { AlertCircle, Ban, RefreshCw, SearchX } from 'lucide-react';
import { ERROR_KINDS } from '../../api/client.js';
import BackendPendingNotice from './BackendPendingNotice.jsx';
import Button from './Button.jsx';

export default function ErrorBanner({ error, onRetry, pendingPhase = 'Phases 3–6', pendingFeature }) {
  if (!error) return null;

  if (error.kind === ERROR_KINDS.ENDPOINT_UNAVAILABLE) {
    return (
      <BackendPendingNotice
        feature={pendingFeature || 'This endpoint'}
        phase={pendingPhase}
        endpoint={error.endpoint}
      />
    );
  }

  let Icon = AlertCircle;
  let title = 'Request Failed';
  let alertClass = 'alert-error';

  if (error.kind === ERROR_KINDS.FORBIDDEN) {
    Icon = Ban;
    title = 'Permission Denied (403)';
    alertClass = 'alert-warning';
  } else if (error.kind === ERROR_KINDS.NOT_FOUND) {
    Icon = SearchX;
    title = 'Resource Not Found (404)';
    alertClass = 'alert-warning';
  } else if (error.kind === ERROR_KINDS.AUTH_ERROR) {
    title = 'Authentication Error (401)';
  } else if (error.kind === ERROR_KINDS.NETWORK_OR_SERVER) {
    title = error.status ? `Server Error (${error.status})` : 'Network Error';
  }

  return (
    <div className={`alert ${alertClass}`} role="alert">
      <div style={{ display: 'flex', gap: 'var(--space-3)', alignItems: 'flex-start' }}>
        <Icon size={18} style={{ flexShrink: 0, marginTop: '2px' }} />
        <div>
          <strong>{title}</strong>
          <div style={{ marginTop: '2px', fontSize: '0.875rem' }}>{error.message}</div>
        </div>
      </div>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          <RefreshCw size={14} /> Retry
        </Button>
      )}
    </div>
  );
}
