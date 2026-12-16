export function formatStrikeRate(runs = 0, balls = 0) {
  if (!balls || balls <= 0) return 'N/A';
  return ((runs / balls) * 100).toFixed(1);
}

export function oversToBalls(overs = 0) {
  const text = String(overs ?? '0').trim();
  if (!text) return 0;
  if (!text.includes('.')) {
    const whole = Number(text);
    if (!Number.isInteger(whole) || whole < 0) return 0;
    return whole * 6;
  }
  const [wholeStr, ballStr] = text.split('.');
  const whole = Number(wholeStr || 0);
  const balls = Number(ballStr);
  if (!Number.isInteger(whole) || !Number.isInteger(balls) || whole < 0 || balls < 0 || balls > 5) {
    return 0;
  }
  return whole * 6 + balls;
}

export function formatEconomy(runsConceded = 0, overs = 0) {
  const totalBalls = oversToBalls(overs);
  if (totalBalls <= 0) return 'N/A';
  return ((runsConceded / totalBalls) * 6).toFixed(2);
}

export function formatBattingAverage(runs = 0, matches = 0, notOuts = 0) {
  const dismissals = Math.max((matches || 0) - (notOuts || 0), 0);
  if (dismissals === 0) return 'N/A';
  return (runs / dismissals).toFixed(1);
}

export function formatMetric(value, suffix = '') {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return 'N/A';
  }
  return `${value}${suffix}`;
}

export function toLocalDateTimeInput(isoString) {
  if (!isoString) return '';
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return String(isoString).slice(0, 16);
  const offsetMs = dt.getTimezoneOffset() * 60000;
  return new Date(dt.getTime() - offsetMs).toISOString().slice(0, 16);
}

export function localInputToUtcIso(localValue) {
  if (!localValue) return '';
  const dt = new Date(localValue);
  if (Number.isNaN(dt.getTime())) return localValue;
  return dt.toISOString();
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
  const present = records.filter((r) => r.status === 'present').length;
  const absent = records.filter((r) => r.status === 'absent').length;
  const eligible = present + absent;
  if (eligible === 0) return 0;
  return Math.round((present / eligible) * 100);
}
