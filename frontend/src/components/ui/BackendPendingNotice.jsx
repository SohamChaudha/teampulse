import { Clock } from 'lucide-react';

export default function BackendPendingNotice({
  feature = 'This feature',
  phase = 'Phases 3–6',
  endpoint = '',
}) {
  return (
    <div className="alert alert-info" role="status">
      <div style={{ display: 'flex', gap: 'var(--space-3)', alignItems: 'flex-start' }}>
        <Clock size={18} style={{ flexShrink: 0, marginTop: '2px' }} />
        <div>
          <strong>Backend API Pending ({phase})</strong>
          <div style={{ marginTop: '4px', fontSize: '0.85rem' }}>
            {feature} is connected to the Phase 1 API contract
            {endpoint ? ` (${endpoint})` : ''}, which will become live when {phase} backend endpoints are implemented.
          </div>
        </div>
      </div>
    </div>
  );
}
