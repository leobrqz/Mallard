<script lang="ts">
  import { onMount } from 'svelte';
  import Shell from './components/Shell.svelte';
  import Login from './components/Login.svelte';
  import Overview from './components/Overview.svelte';
  import Console from './components/Console.svelte';
  import Players from './components/Players.svelte';
  import Performance from './components/Performance.svelte';
  import Backups from './components/Backups.svelte';
  import Files from './components/Files.svelte';
  import Plugins from './components/Plugins.svelte';
  import Host from './components/Host.svelte';
  import Schedules from './components/Schedules.svelte';
  import Config from './components/Config.svelte';
  import Update from './components/Update.svelte';
  import Webhooks from './components/Webhooks.svelte';
  import Access from './components/Access.svelte';
  import Audit from './components/Audit.svelte';
  import Security from './components/Security.svelte';
  import Alerts from './components/Alerts.svelte';
  import Settings from './components/Settings.svelte';
  import CommandPalette from './components/CommandPalette.svelte';
  import ConfirmDialog from './components/ConfirmDialog.svelte';
  import AboutDialog from './components/AboutDialog.svelte';
  import DuckLogo from './components/DuckLogo.svelte';
  import { api, logout } from './lib/api';
  import { nav, navigate, parseRoute } from './lib/router.svelte';
  import { ui } from './lib/ui.svelte';
  import type { MeData, ServerRow } from './lib/types';
  import { CircleCheck, RefreshCw, Server, ShieldAlert } from '@lucide/svelte';

  let me = $state<MeData | null>(null);
  let booting = $state(true);

  const route = $derived(parseRoute(nav.path, nav.search));
  const activeServer = $derived.by<ServerRow | null>(() => {
    if (!me) return null;
    if ('serverId' in route && route.serverId) {
      return me.servers.find((s) => s.id === route.serverId) ?? null;
    }
    if (route.name === 'settings' && me.servers.length > 0) {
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

  onMount(() => {
    loadMe();
    window.addEventListener('mallard-unauthorized', onUnauthorized);
    window.addEventListener('keydown', onGlobalKey);
    return () => {
      window.removeEventListener('mallard-unauthorized', onUnauthorized);
      window.removeEventListener('keydown', onGlobalKey);
    };
  });

  $effect(() => {
    if (!me) return;
    if (route.name === 'login') {
      navigate('/mallard/', { replace: true });
      return;
    }
    if (route.name === 'home') {
      if (me.servers.length === 0) return;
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
</script>

{#if booting && route.name !== 'login'}
  <div class="boot-screen">
    <span class="boot-mark"><DuckLogo size={36} /></span>
    <span>Loading Mallard…</span>
  </div>
{:else if !me || route.name === 'login'}
  <Login onAuthenticated={onAuthenticated} nextPath={nav.path + nav.search} />
{:else}
  <Shell
    {me}
    {activeServer}
    page={route.name === 'overview' || route.name === 'console' || route.name === 'players' || route.name === 'performance' || route.name === 'backups' || route.name === 'files' || route.name === 'plugins' || route.name === 'host' || route.name === 'schedules' || route.name === 'config' || route.name === 'update' || route.name === 'webhooks' || route.name === 'settings' || route.name === 'access' || route.name === 'audit' || route.name === 'security' || route.name === 'alerts' || route.name === 'notfound' ? route.name : 'home'}
    onLogout={handleLogout}
  >
    {#if route.name === 'overview' && activeServer}
      <Overview
        {me}
        server={activeServer}
        serverId={activeServer.id}
        range={route.query.get('range') ?? '1h'}
        selectedPlayer={route.query.get('player')}
        onRefresh={refreshMe}
      />
    {:else if route.name === 'console' && activeServer}
      <Console {me} server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'players' && activeServer}
      <Players server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'performance' && activeServer}
      <Performance server={activeServer} serverId={activeServer.id} range={route.query.get('range') ?? '1h'} onRefresh={refreshMe} />
    {:else if route.name === 'backups' && activeServer}
      <Backups server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'files' && activeServer}
      <Files server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'plugins' && activeServer}
      <Plugins server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'host' && activeServer}
      <Host server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'schedules' && activeServer}
      <Schedules server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'config' && activeServer}
      <Config {me} server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'update' && activeServer}
      <Update server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'webhooks' && activeServer}
      <Webhooks server={activeServer} serverId={activeServer.id} onRefresh={refreshMe} />
    {:else if route.name === 'access'}
      <Access {me} />
    {:else if route.name === 'audit'}
      <Audit {me} />
    {:else if route.name === 'security'}
      <Security {me} />
    {:else if route.name === 'alerts'}
      <Alerts {me} />
    {:else if route.name === 'settings'}
      <Settings {me} {activeServer} onLogout={handleLogout} />
    {:else if ('serverId' in route && route.serverId) || route.name === 'notfound'}
      <div class="center-state">
        <div class="state-icon"><ShieldAlert size={22} /></div>
        <h1>Server not available</h1>
        <p>This server does not exist or is not assigned to your account. Per-server roles are enforced by the backend.</p>
        <button class="btn btn-primary" onclick={() => navigate('/mallard/')}>Go to my servers</button>
      </div>
    {:else if me.servers.length === 0}
      <div class="center-state">
        <div class="state-icon duck"><DuckLogo size={30} /></div>
        <h1>No servers assigned yet</h1>
        <p>Your account <strong>{me.user.username}</strong> has no server permissions. An administrator can assign a role with access to a server in the Crafty panel.</p>
        <div class="state-actions">
          <button class="btn" onclick={() => refreshMe()}><RefreshCw size={13} /> Refresh</button>
          <a class="btn btn-primary" href="/panel/dashboard">Open Crafty panel</a>
        </div>
      </div>
    {:else}
      <div class="center-state">
        <div class="state-icon"><RefreshCw size={20} class="spin" /></div>
        <h1>Opening workspace…</h1>
        <p>Choose a server from the sidebar.</p>
      </div>
    {/if}
  </Shell>

  <CommandPalette {me} {activeServer} onLogout={handleLogout} onRefresh={refreshMe} />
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
  .state-icon.duck {
    color: var(--accent);
    border-color: var(--accent-border);
    background: var(--accent-soft);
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
  .state-actions {
    display: flex;
    gap: 8px;
    margin-top: 12px;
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
  .spin {
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
</style>
