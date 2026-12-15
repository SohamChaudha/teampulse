export default function AttendanceRing({ percentage = 0, label = 'Attendance' }) {
  const clamped = Math.min(Math.max(Number(percentage) || 0, 0), 100);
  const radius = 42;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (clamped / 100) * circumference;

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-4)' }}>
      <svg width="104" height="104" viewBox="0 0 104 104" role="img" aria-label={`${label}: ${clamped}%`}>
        <circle
          cx="52"
          cy="52"
          r={radius}
          fill="none"
          stroke="var(--color-surface-muted)"
          strokeWidth="10"
        />
        <circle
          cx="52"
          cy="52"
          r={radius}
          fill="none"
          stroke="var(--color-primary)"
          strokeWidth="10"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          strokeLinecap="round"
          transform="rotate(-90 52 52)"
        />
        <text
          x="52"
          y="56"
          textAnchor="middle"
          fontSize="18"
          fontWeight="700"
          fill="var(--color-text)"
        >
          {clamped}%
        </text>
      </svg>
      <div>
        <div style={{ fontWeight: 600 }}>{label}</div>
        <div style={{ fontSize: '0.85rem', color: 'var(--color-text-muted)' }}>
          Based on recorded training attendance
        </div>
      </div>
    </div>
  );
}
