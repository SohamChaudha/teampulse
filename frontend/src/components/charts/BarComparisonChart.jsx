export default function BarComparisonChart({ items = [], valueLabel = 'Value', color = 'var(--color-primary)' }) {
  if (!items.length) {
    return <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>No performance data available yet.</p>;
  }

  const maxValue = Math.max(...items.map((item) => Number(item.value) || 0), 1);

  return (
    <div className="stack" role="img" aria-label={`Bar comparison chart for ${valueLabel}`}>
      {items.map((item) => {
        const numeric = Number(item.value) || 0;
        const pct = Math.max(Math.round((numeric / maxValue) * 100), numeric > 0 ? 4 : 0);
        return (
          <div key={item.id || item.label}>
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                fontSize: '0.85rem',
                marginBottom: '4px',
              }}
            >
              <span style={{ fontWeight: 600 }}>{item.label}</span>
              <span className="tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
                {numeric} {valueLabel}
              </span>
            </div>
            <svg width="100%" height="10" aria-hidden="true">
              <rect x="0" y="0" width="100%" height="10" rx="5" fill="var(--color-surface-muted)" />
              <rect x="0" y="0" width={`${pct}%`} height="10" rx="5" fill={color} />
            </svg>
          </div>
        );
      })}
    </div>
  );
}
