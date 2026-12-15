import { Loader2 } from 'lucide-react';

export default function LoadingSpinner({ label = 'Loading...' }) {
  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 'var(--space-2)',
        color: 'var(--color-text-muted)',
        padding: 'var(--space-4) 0',
      }}
    >
      <Loader2 size={18} />
      <span>{label}</span>
    </div>
  );
}
