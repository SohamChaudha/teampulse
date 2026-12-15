export default function DataTable({ columns, rows, keyField, emptyMessage = 'No records available.' }) {
  if (!rows || rows.length === 0) {
    return <p style={{ color: 'var(--color-text-muted)', margin: 0 }}>{emptyMessage}</p>;
  }

  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col.key}>{col.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={row[keyField] ?? index}>
              {columns.map((col) => (
                <td key={col.key} className={col.numeric ? 'tabular-nums' : ''}>
                  {col.render ? col.render(row) : row[col.key] ?? '—'}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
