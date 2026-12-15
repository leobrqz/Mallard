export function bytes(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '—';
  if (n < 1024) return `${Math.round(n)} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2)} ${units[i]}`;
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return 'Never';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return 'Not recorded';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('en-GB', {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false
  });
}

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return 'never';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const diff = Date.now() - d.getTime();
  const abs = Math.abs(diff);
  if (abs < 15000) return 'just now';
  if (abs < 60000) return `${Math.round(abs / 1000)}s ago`;
  if (abs < 3600000) return `${Math.round(abs / 60000)}m ago`;
  if (abs < 86400000) return `${Math.round(abs / 3600000)}h ago`;
  return `${Math.round(abs / 86400000)}d ago`;
}

export function titleCase(s: string): string {
  return s.replace(/(^|[\s_-])(\w)/g, (_, a, b) => `${a}${b.toUpperCase()}`);
}

export function parseLogLevel(text: string): 'info' | 'warn' | 'error' | 'debug' | 'unknown' {
  const upper = text.toUpperCase();
  if (/\/ERROR\]|\/SEVERE\]|\/FATAL\]|\bERROR\b|\bFATAL\b|\bSEVERE\b|Exception\b|Caused by:/.test(upper)) {
    return 'error';
  }
  if (/\/WARN\]|\bWARN(ING)?\b/.test(upper)) return 'warn';
  if (/\bDEBUG\b|\[DEBUG\]/.test(upper)) return 'debug';
  if (/\/INFO\]|\bINFO\b/.test(upper)) return 'info';
  return 'unknown';
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return parts.slice(0, 2).map((p) => p[0]?.toUpperCase() ?? '').join('');
}
