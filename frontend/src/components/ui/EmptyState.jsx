export default function EmptyState({ title, description, action }) {
  return (
    <div
      className="card"
      style={{
        textAlign: 'center',
        padding: 'var(--space-8) var(--space-4)',
      }}
    >
      <h3 style={{ marginBottom: 'var(--space-2)' }}>{title}</h3>
      <p style={{ color: 'var(--color-text-muted)', marginBottom: action ? 'var(--space-4)' : 0 }}>
        {description}
      </p>
      {action}
    </div>
  );
}
