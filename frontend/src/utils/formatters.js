export function formatStrikeRate(runs = 0, balls = 0) {
  if (!balls || balls <= 0) return '0.0';
  return ((runs / balls) * 100).toFixed(1);
}

export function oversToBalls(overs = 0) {
  const numeric = Number(overs) || 0;
  const wholeOvers = Math.floor(numeric);
  const partialBalls = Math.round((numeric - wholeOvers) * 10);
  return wholeOvers * 6 + Math.min(Math.max(partialBalls, 0), 5);
}

export function formatEconomy(runsConceded = 0, overs = 0) {
  const totalBalls = oversToBalls(overs);
  if (totalBalls <= 0) return '0.00';
  return ((runsConceded / totalBalls) * 6).toFixed(2);
}

export function formatBattingAverage(runs = 0, matches = 0, notOuts = 0) {
  const dismissals = Math.max((matches || 0) - (notOuts || 0), 0);
  if (dismissals === 0) return runs > 0 ? `${runs}*` : '0.0';
  return (runs / dismissals).toFixed(1);
}

export function formatDate(value) {
  if (!value) return 'TBD';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function formatDateTime(value) {
  if (!value) return 'TBD';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function computeAttendanceRate(records = []) {
  if (!records.length) return 0;
  const attended = records.filter((r) => r.status === 'present' || r.status === 'late').length;
  return Math.round((attended / records.length) * 100);
}
