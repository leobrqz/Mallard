export const nav = $state({
  path: typeof window === 'undefined' ? '/mallard/' : window.location.pathname,
  search: typeof window === 'undefined' ? '' : window.location.search
});

function sync() {
  nav.path = window.location.pathname;
  nav.search = window.location.search;
}

if (typeof window !== 'undefined') {
  window.addEventListener('popstate', sync);
}

export type Section = 'overview' | 'console' | 'players' | 'performance' | 'backups' | 'files' | 'plugins' | 'host' | 'schedules' | 'config' | 'update' | 'webhooks';

export function navigate(to: string, opts: { replace?: boolean } = {}) {
  const url = new URL(to, window.location.origin);
  if (opts.replace) {
    window.history.replaceState({}, '', url);
  } else if (url.pathname + url.search !== window.location.pathname + window.location.search) {
    window.history.pushState({}, '', url);
  }
  sync();
}

export function updateQuery(patch: Record<string, string | null>, replace = true) {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(patch)) {
    if (value === null || value === '') url.searchParams.delete(key);
    else url.searchParams.set(key, value);
  }
  navigate(url.pathname + url.search, { replace });
}

export function parseRoute(path: string, search: string) {
  const clean = path.replace(/^\/mallard\/?/, '/');
  const query = new URLSearchParams(search);
  if (clean === '/' || clean === '') return { name: 'home' as const, query };
  if (clean === '/login') return { name: 'login' as const, query };
  if (clean === '/settings') return { name: 'settings' as const, query };
  if (clean === '/settings/access') return { name: 'access' as const, query };
  if (clean === '/settings/audit') return { name: 'audit' as const, query };
  if (clean === '/settings/security') return { name: 'security' as const, query };
  if (clean === '/settings/alerts') return { name: 'alerts' as const, query };
  const m = clean.match(/^\/servers\/([a-z0-9-]+)\/(overview|console|players|performance|backups|files|plugins|host|schedules|config|update|webhooks)\/?$/i);
  if (m) {
    const section = m[2].toLowerCase() as Section;
    return {
      name: section,
      serverId: m[1],
      query
    };
  }
  return { name: 'notfound' as const, query };
}
