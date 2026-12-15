export default function StatCard({ label, value, meta, icon: Icon }) {
  return (
    <div className="card stat-card">
      <div>
        <div className="stat-card-label">{label}</div>
        <div className="stat-card-value tabular-nums">{value}</div>
        {meta && <div className="stat-card-meta">{meta}</div>}
      </div>
      {Icon && (
        <span
          aria-hidden="true"
          style={{
            padding: '10px',
            borderRadius: '10px',
            background: 'var(--color-primary-soft)',
            color: 'var(--color-primary)',
            display: 'inline-flex',
          }}
        >
          <Icon size={20} />
        </span>
      )}
    </div>
  );
}
