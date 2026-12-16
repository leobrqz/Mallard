<script lang="ts">
  import { onMount } from 'svelte';
  import type { Component } from 'svelte';
  import Shell from './components/Shell.svelte';
  import Login from './components/Login.svelte';
  import ConfirmDialog from './components/ConfirmDialog.svelte';
  import AboutDialog from './components/AboutDialog.svelte';
  import DuckLogo from './components/DuckLogo.svelte';
  import { api, logout } from './lib/api';
  import { nav, navigate, parseRoute, type ShellPage } from './lib/router.svelte';
  import { ui } from './lib/ui.svelte';
  import type { MeData, ServerRow } from './lib/types';
  import { CircleCheck, RefreshCw, ShieldAlert } from '@lucide/svelte';

  type RouteLoader = () => Promise<{ default: Component<any> }>;

  const loaders: Record<string, RouteLoader> = {
    servers: () => import('./components/Servers.svelte'),
    'create-server': () => import('./components/CreateServer.svelte'),
    'panel-config': () => import('./components/PanelConfig.svelte'),
    overview: () => import('./components/Overview.svelte'),
    console: () => import('./components/Console.svelte'),
    players: () => import('./components/Players.svelte'),
    performance: () => import('./components/Performance.svelte'),
    backups: () => import('./components/Backups.svelte'),
    files: () => import('./components/Files.svelte'),
    plugins: () => import('./components/Plugins.svelte'),
    host: () => import('./components/Host.svelte'),
    schedules: () => import('./components/Schedules.svelte'),
    config: () => import('./components/Config.svelte'),
    update: () => import('./components/Update.svelte'),
    webhooks: () => import('./components/Webhooks.svelte'),
    access: () => import('./components/Access.svelte'),
    audit: () => import('./components/Audit.svelte'),
    security: () => import('./components/Security.svelte'),
    alerts: () => import('./components/Alerts.svelte'),
    settings: () => import('./components/Settings.svelte')
  };

  const globalRoutes = new Set(['servers', 'create-server', 'panel-config', 'access', 'audit', 'security', 'alerts', 'settings']);
  const serverRoutes = new Set(['overview', 'console', 'players', 'performance', 'backups', 'files', 'plugins', 'host', 'schedules', 'config', 'update', 'webhooks']);

  let me = $state<MeData | null>(null);
  let booting = $state(true);
  let components = $state<Record<string, Component<any>>>({});
  let routeErrors = $state<Record<string, string>>({});
  let paletteComponent = $state<Component<any> | null>(null);
  const pending = new Map<string, Promise<void>>();
  let paletteRequested = false;

  const route = $derived(parseRoute(nav.path, nav.search));
  const shellPage = $derived<ShellPage>(route.name === 'login' ? 'home' : route.name);
  const routeComponent = $derived(route.name in loaders ? components[route.name] : null);
  const routeErrorText = $derived(routeErrors[route.name] ?? '');
  const activeServer = $derived.by<ServerRow | null>(() => {
    if (!me) return null;
    if ('serverId' in route && route.serverId) {
      return me.servers.find((s) => s.id === route.serverId) ?? null;
    }
    if (me.servers.length > 0) {
      let last = '';
      try { last = localStorage.getItem('mallard-last-server') ?? ''; } catch { /* ignore */ }
      return me.servers.find((s) => s.id === last) ?? me.servers[0];
    }
    return null;
  });

  async function loadMe(silent = false) {
    try {
      const data = await api<MeData>('/me');
      me = data;
    } catch {
      if (!silent) me = null;
    } finally {
      booting = false;
    }
  }

  async function refreshMe() {
    await loadMe(true);
  }

  async function handleLogout() {
    await logout();
    me = null;
    ui.paletteOpen = false;
    ui.aboutOpen = false;
    navigate('/mallard/login', { replace: true });
  }

  function onAuthenticated(data: MeData) {
    me = data;
  }

  function onUnauthorized() {
    if (route.name === 'login') return;
    me = null;
    navigate('/mallard/login', { replace: true });
  }

  function onGlobalKey(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      if (route.name === 'login') return;
      e.preventDefault();
      ui.paletteOpen = !ui.paletteOpen;
      ui.mobileNavOpen = false;
    }
  }

  function onServerCreated() {
    void refreshMe();
  }

  async function loadRoute(name: string) {
    if (components[name] || !(name in loaders) || pending.has(name)) return;
    const task = loaders[name]()
      .then((mod) => {
        const comp = mod?.default;
        if (!comp) throw new Error('The page module did not export a component');
        components = { ...components, [name]: comp };
        if (routeErrors[name]) {
          const next = { ...routeErrors };
          delete next[name];
          routeErrors = next;
        }
      })
      .catch((err) => {
        routeErrors = {
          ...routeErrors,
          [name]: err instanceof Error ? err.message : 'Could not load this page'
        };
      })
      .finally(() => {
        pending.delete(name);
      });
    pending.set(name, task);
    await task;
  }

  function retryRoute(name: string) {
    if (!routeErrors[name]) return;
    const next = { ...routeErrors };
    delete next[name];
    routeErrors = next;
  }

  onMount(() => {
    loadMe();
    window.addEventListener('mallard-unauthorized', onUnauthorized);
    window.addEventListener('keydown', onGlobalKey);
    window.addEventListener('mallard-server-created', onServerCreated);
    return () => {
      window.removeEventListener('mallard-unauthorized', onUnauthorized);
      window.removeEventListener('keydown', onGlobalKey);
      window.removeEventListener('mallard-server-created', onServerCreated);
    };
  });

  $effect(() => {
    if (!me) return;
    if (route.name === 'login') {
      navigate('/mallard/', { replace: true });
      return;
    }
    if (route.name === 'home') {
      if (me.servers.length === 0) {
        navigate('/mallard/servers', { replace: true });
        return;
      }
      let last = '';
      try { last = localStorage.getItem('mallard-last-server') ?? ''; } catch { /* ignore */ }
      const target = me.servers.find((s) => s.id === last) ?? me.servers[0];
      try { localStorage.setItem('mallard-last-server', target.id); } catch { /* ignore */ }
      navigate(`/mallard/servers/${target.id}/overview`, { replace: true });
    }
  });

  $effect(() => {
    if (!me) return;
    if ('serverId' in route && route.serverId) {
      if (me.servers.some((s) => s.id === route.serverId)) {
        try { localStorage.setItem('mallard-last-server', route.serverId); } catch { /* ignore */ }
      }
    }
  });

  $effect(() => {
    const name = route.name;
    if (!me || name === 'login') return;
    if (!(name in loaders) || components[name] || pending.has(name) || routeErrors[name]) return;
    void loadRoute(name);
  });

  $effect(() => {
    if (!me || route.name === 'login' || paletteRequested) return;
    paletteRequested = true;
    import('./components/CommandPalette.svelte')
      .then((mod) => {
        paletteComponent = mod.default;
      })
      .catch(() => {
        // The palette is an optional convenience; the rest of the app stays usable.
      });
  });
</script>

{#snippet routeFallback()}
  {#if routeErrorText}
    <div class="center-state">
      <div class="state-icon"><ShieldAlert size={22} /></div>
      <h1>Could not load this page</h1>
      <p>{routeErrorText}</p>
      <button class="btn" onclick={() => retryRoute(route.name)}>Try again</button>
    </div>
  {:else}
    <div class="center-state route-loading" role="status" aria-live="polite">
      <div class="state-icon"><RefreshCw size={20} class="spin" /></div>
      <h1>Loading…</h1>
    </div>
  {/if}
{/snippet}

{#if booting && route.name !== 'login'}
  <div class="boot-screen">
    <span class="boot-mark"><DuckLogo size={36} /></span>
    <span>Loading Mallard…</span>
  </div>
{:else if !me || route.name === 'login'}
  <Login onAuthenticated={onAuthenticated} nextPath={nav.path + nav.search} />
{:else}
  <Shell {me} {activeServer} page={shellPage} onLogout={handleLogout}>
    {#if globalRoutes.has(route.name)}
      {#if routeComponent}
        {@const Comp = routeComponent}
        {#if route.name === 'servers'}
          <Comp {me} onRefresh={refreshMe} />
        {:else if route.name === 'create-server'}
          <Comp {me} onRefresh={refreshMe} />
        {:else if route.name === 'panel-config'}
          <Comp {me} />
        {:else if route.name === 'access'}
          <Comp {me} />
        {:else if route.name === 'audit'}
          <Comp {me} />
        {:else if route.name === 'security'}
          <Comp {me} />
        {:else if route.name === 'alerts'}
          <Comp {me} />
        {:else if route.name === 'settings'}
          <Comp {me} {activeServer} onLogout={handleLogout} />
        {/if}
      {:else}
        {@render routeFallback()}
      {/if}
    {:else if serverRoutes.has(route.name) && activeServer}
      {#if routeComponent}
        {@const Comp = routeComponent}
        {#if route.name === 'overview'}
          <Comp
            {me}
            server={activeServer}
            serverId={activeServer.id}
            range={route.query.get('range') ?? '1h'}
            selectedPlayer={route.query.get('player')}
            onRefresh={refreshMe}
          />
        {:else if route.name === 'console'}
          <Comp {me} server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'players'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'performance'}
          <Comp
            server={activeServer}
            serverId={activeServer.id}
            range={route.query.get('range') ?? '1h'}
            onRefresh={refreshMe}
          />
        {:else if route.name === 'backups'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'files'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'plugins'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'host'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'schedules'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'config'}
          <Comp {me} server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'update'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {:else if route.name === 'webhooks'}
          <Comp server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
        {/if}
      {:else}
        {@render routeFallback()}
      {/if}
    {:else if serverRoutes.has(route.name) || route.name === 'notfound'}
      <div class="center-state">
        <div class="state-icon"><ShieldAlert size={22} /></div>
        <h1>Server not available</h1>
        <p>This server does not exist or is not assigned to your account. Per-server roles are enforced by the backend.</p>
        <button class="btn btn-primary" onclick={() => navigate('/mallard/servers')}>Go to my servers</button>
      </div>
    {:else}
      <div class="center-state">
        <div class="state-icon"><RefreshCw size={20} class="spin" /></div>
        <h1>Opening workspace…</h1>
        <p>Choose a server from the sidebar.</p>
      </div>
    {/if}
  </Shell>

  {#if paletteComponent}
    {@const Palette = paletteComponent}
    <Palette {me} {activeServer} onLogout={handleLogout} onRefresh={refreshMe} />
  {/if}
{/if}

<ConfirmDialog />
{#if me}<AboutDialog {me} />{/if}

<div class="toast-stack" aria-live="polite">
  {#each ui.toasts as t (t.id)}
    <div class="toast animate-pop" class:success={t.tone === 'success'} class:error={t.tone === 'error'}>
      {#if t.tone === 'success'}<CircleCheck size={14} />{/if}
      <span>{t.text}</span>
    </div>
  {/each}
</div>

<style>
  .boot-screen {
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 12px;
    color: var(--muted);
    font-size: 12.5px;
  }
  .boot-mark {
    color: var(--accent);
    display: inline-flex;
    animation: pulse 1.4s ease-in-out infinite;
  }
  @keyframes pulse {
    0%, 100% { opacity: 0.55; transform: scale(0.96); }
    50% { opacity: 1; transform: scale(1); }
  }
  .center-state {
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    padding: 24px;
    gap: 6px;
  }
  .state-icon {
    width: 48px;
    height: 48px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 12px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--muted);
    margin-bottom: 8px;
  }
  .center-state h1 {
    margin: 0;
    font-size: 18px;
    font-weight: 630;
    letter-spacing: -0.02em;
  }
  .center-state p {
    margin: 0;
    max-width: 420px;
    color: var(--muted);
    font-size: 13px;
    line-height: 1.55;
  }
  .toast-stack {
    position: fixed;
    right: 16px;
    top: 60px;
    z-index: 130;
    display: grid;
    gap: 8px;
    justify-items: end;
    pointer-events: none;
  }
  .toast {
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 9px 12px;
    border: 1px solid var(--border-strong);
    border-radius: 8px;
    background: var(--surface);
    color: var(--text-soft);
    font-size: 12.5px;
    box-shadow: var(--shadow);
    max-width: 360px;
  }
  .toast.success {
    border-color: var(--accent-border);
    color: var(--accent-bright);
  }
  .toast.error {
    border-color: color-mix(in srgb, var(--danger) 40%, var(--border));
    color: var(--danger);
  }
</style>
