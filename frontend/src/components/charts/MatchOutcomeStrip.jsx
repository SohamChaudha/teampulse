export default function MatchOutcomeStrip({ won = 0, lost = 0, draw = 0 }) {
  const total = won + lost + draw;
  if (total === 0) {
    return <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>No completed match results yet.</p>;
  }

  const segments = [
    { key: 'won', label: 'Won', count: won, color: 'var(--color-success)' },
    { key: 'draw', label: 'Draw / NR', count: draw, color: 'var(--color-accent)' },
    { key: 'lost', label: 'Lost', count: lost, color: 'var(--color-danger)' },
  ];

  return (
    <div className="stack" style={{ gap: 'var(--space-2)' }}>
      <div
        style={{
          display: 'flex',
          height: '12px',
          borderRadius: '999px',
          overflow: 'hidden',
          background: 'var(--color-surface-muted)',
        }}
        role="img"
        aria-label={`Match results: ${won} won, ${draw} draw, ${lost} lost`}
      >
        {segments.map(
          (seg) =>
            seg.count > 0 && (
              <div
                key={seg.key}
                style={{
                  width: `${(seg.count / total) * 100}%`,
                  background: seg.color,
                }}
              />
            ),
        )}
      </div>
      <div className="row-wrap" style={{ fontSize: '0.85rem', color: 'var(--color-text-muted)' }}>
        {segments.map((seg) => (
          <span key={seg.key} className="tabular-nums">
            <strong style={{ color: seg.color }}>{seg.count}</strong> {seg.label}
          </span>
        ))}
      </div>
    </div>
  );
}
