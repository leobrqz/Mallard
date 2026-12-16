<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    Archive,
    BellRing,
    Clock3,
    Gauge,
    LoaderCircle,
    Plus,
    RefreshCw,
    TerminalSquare,
    Users
  } from '@lucide/svelte';
  import DuckLogo from './DuckLogo.svelte';
  import { api } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { relativeTime } from '../lib/format';
  import type { MeData, ServerOverviewCard, ServersOverviewData } from '../lib/types';

  let { me, onRefresh }: { me: MeData; onRefresh?: () => Promise<void> | void } = $props();

  let data = $state<ServersOverviewData | null>(null);
  let loading = $state(true);
  let refreshing = $state(false);
  let error = $state('');

  const canCreate = $derived(Boolean(data?.can_create_server ?? me.can_create_server));

  const permissionLabels: [keyof NonNullable<ServerOverviewCard['permissions']>, string][] = [
    ['commands', 'Commands'],
    ['terminal', 'Terminal'],
    ['logs', 'Logs'],
    ['schedule', 'Schedule'],
    ['backup', 'Backup'],
    ['files', 'Files'],
    ['config', 'Config'],
    ['players', 'Players']
  ];

  async function load(silent = false) {
    if (silent) refreshing = true;
    else loading = true;
    try {
      data = await api<ServersOverviewData>('/servers/overview');
      error = '';
    } catch (err) {
      if (!data) error = err instanceof Error ? err.message : 'Could not load servers';
    } finally {
      loading = false;
      refreshing = false;
    }
  }

  async function refresh() {
    if (loading || refreshing) return;
    await load(true);
    await onRefresh?.();
  }

  function onVisibility() {
    if (document.visibilityState === 'visible' && !loading) void load(true);
  }

  onMount(() => {
    void load();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load(true);
    }, 8000);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  });

  function typeLabel(type: string): string {
    const map: Record<string, string> = {
      'minecraft-java': 'Minecraft Java',
      'minecraft-bedrock': 'Minecraft Bedrock',
      hytale: 'Hytale',
      steam_cmd: 'SteamCMD',
      'steam-cmd': 'SteamCMD',
      custom: 'Custom process',
      none: 'Custom process'
    };
    return map[type] ?? (type ? type.replaceAll('_', ' ').replace(/(^|\s)\w/g, (m) => m.toUpperCase()) : 'Unknown');
  }

  function modeLabel(type: string): string {
    const map: Record<string, string> = {
      'minecraft-java': 'Java edition',
      'minecraft-bedrock': 'Bedrock edition',
      hytale: 'Hytale',
      steam_cmd: 'SteamCMD',
      'steam-cmd': 'SteamCMD',
      custom: 'Custom process',
      none: 'Custom process'
    };
    return map[type] ?? (type || 'server');
  }

  function statusOf(server: ServerOverviewCard): { label: string; tone: 'ok' | 'warn' | 'danger' | 'muted' } {
    if (server.crashed) return { label: 'Crashed', tone: 'danger' };
    if (server.available === false) return { label: 'Unknown', tone: 'muted' };
    if (server.running) {
      if (server.stale) return { label: 'Stale', tone: 'warn' };
      return { label: 'Online', tone: 'ok' };
    }
    return { label: 'Offline', tone: 'muted' };
  }

  function playerNames(server: ServerOverviewCard): string {
    return (server.players ?? []).map((p) => p.name).filter(Boolean).join(', ');
  }

  function tpsSummary(server: ServerOverviewCard): string {
    const telemetry = server.telemetry;
    if (!telemetry?.available) return 'TPS not reported';
    const tps = (telemetry.tps ?? []).filter((v) => typeof v === 'number' && Number.isFinite(v));
    if (!tps.length) return 'TPS not reported';
    const base = `TPS ${tps[0].toFixed(2)}`;
    const mspt = telemetry.mspt;
    if (typeof mspt === 'number' && Number.isFinite(mspt)) return `${base} · ${mspt.toFixed(1)} ms MSPT`;
    return base;
  }

  function hasTps(server: ServerOverviewCard): boolean {
    const telemetry = server.telemetry;
    return Boolean(telemetry?.available && (telemetry.tps ?? []).some((v) => typeof v === 'number' && Number.isFinite(v)));
  }

  function severityClass(severity: string): string {
    const s = (severity || '').toLowerCase();
    if (s === 'critical' || s === 'error' || s === 'danger') return 'danger';
    if (s === 'warning' || s === 'warn') return 'warn';
    return 'info';
  }

  function grantedPermissions(server: ServerOverviewCard): string[] {
    const perms = server.permissions;
    if (!perms) return [];
    return permissionLabels.filter(([key]) => Boolean(perms[key])).map(([, label]) => label);
  }
</script>

<svelte:head><title>Servers · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Servers</h1>
          <span class="pill" class:pill-info={!data}>{data ? data.servers.length : '…'}</span>
        </div>
        <p class="head-sub">All servers assigned to your account with live status, players, telemetry, alerts and latest backups</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={refresh} disabled={loading || refreshing} aria-label="Refresh servers" title="Refresh servers">
          <RefreshCw size={15} class={loading || refreshing ? 'spin' : ''} />
        </button>
        {#if canCreate}
          <button class="btn btn-primary" onclick={() => navigate('/mallard/servers/new')}>
            <Plus size={14} /> New server
          </button>
        {/if}
      </div>
    </header>

    {#if loading && !data}
      <div class="loading-state" role="status" aria-live="polite">
        <LoaderCircle size={18} class="spin" />
        <span>Loading servers…</span>
      </div>
    {:else if error && !data}
      <div class="center-state">
        <div class="state-icon error"><AlertTriangle size={22} /></div>
        <h1>Could not load servers</h1>
        <p>{error}</p>
        <button class="btn" onclick={() => load()}><RefreshCw size={13} /> Try again</button>
      </div>
    {:else if data && data.servers.length === 0}
      <div class="center-state">
        <div class="state-icon duck"><DuckLogo size={30} /></div>
        {#if canCreate}
          <h1>No servers yet</h1>
          <p>Create your first server to start managing it from Mallard.</p>
          <button class="btn btn-primary" onclick={() => navigate('/mallard/servers/new')}>
            <Plus size={14} /> Create your first server
          </button>
        {:else}
          <h1>No servers assigned yet</h1>
          <p>Your account <strong>{me.user.username}</strong> has no server permissions. An administrator can assign a role with access to a server in Access.</p>
          <button class="btn" onclick={refresh}><RefreshCw size={13} /> Refresh</button>
        {/if}
      </div>
    {:else if data}
      {#if error}
        <div class="error-banner" role="alert"><AlertTriangle size={14} /><span>{error}</span></div>
      {/if}
      <div class="server-grid">
        {#each data.servers as server (server.id)}
          {@const status = statusOf(server)}
          {@const names = playerNames(server)}
          {@const perms = grantedPermissions(server)}
          <article class="server-card" aria-labelledby={`server-title-${server.id}`}>
            <div class="card-head">
              <span class="server-avatar">{server.name.slice(0, 1).toUpperCase()}</span>
              <div class="card-title-wrap">
                <div class="card-title-line">
                  <h2 id={`server-title-${server.id}`}>{server.name}</h2>
                  <span class="pill status-pill" class:pill-ok={status.tone === 'ok'} class:pill-warn={status.tone === 'warn'} class:pill-danger={status.tone === 'danger'}>
                    <span class="status-dot" class:on={status.tone === 'ok'}></span>
                    {status.label}
                  </span>
                </div>
                <div class="badge-row">
                  <span class="type-badge">{typeLabel(server.type)}</span>
                  {#if server.version}<span class="version-badge">{server.version}</span>{/if}
                  {#if server.world_name}<span class="world-badge">World: {server.world_name}</span>{/if}
                </div>
              </div>
            </div>

            <p class="description">{server.description || 'No description reported for this server.'}</p>

            <div class="card-facts">
              <div class="fact-row">
                <span class="fact-icon"><Users size={14} /></span>
                <span class="fact-label">Players</span>
                <span class="fact-value">
                  {#if server.running}
                    {#if server.online > 0 || names}
                      <span class="strong">{server.online}/{server.max} online</span>{#if names}<span class="names"> · {names}</span>{/if}
                    {:else}
                      No players online
                    {/if}
                  {:else}
                    Unavailable offline
                  {/if}
                </span>
              </div>

              <div class="fact-row">
                <span class="fact-icon"><Gauge size={14} /></span>
                <span class="fact-label">Telemetry</span>
                <span class="fact-value" class:muted={!hasTps(server)}>
                  {tpsSummary(server)}
                  {#if !server.telemetry?.available && server.telemetry?.reason}
                    <span class="reason" title={server.telemetry.reason}>· {server.telemetry.reason}</span>
                  {/if}
                </span>
              </div>

              <div class="fact-row">
                <span class="fact-icon"><BellRing size={14} /></span>
                <span class="fact-label">Alerts</span>
                <span class="fact-value">
                  {#if (server.active_alerts ?? []).length === 0}
                    No active alerts
                  {:else}
                    <span class="alert-list">
                      {#each (server.active_alerts ?? []).slice(0, 2) as alert (alert.key)}
                        <span class="alert-chip {severityClass(alert.severity)}" title={alert.message}>{alert.label}</span>
                      {/each}
                      {#if (server.active_alerts ?? []).length > 2}
                        <span class="muted">+{(server.active_alerts ?? []).length - 2} more</span>
                      {/if}
                    </span>
                  {/if}
                </span>
              </div>

              <div class="fact-row">
                <span class="fact-icon"><Archive size={14} /></span>
                <span class="fact-label">Backup</span>
                <span class="fact-value">
                  {#if server.latest_backup}
                    <span class="strong">{server.latest_backup.name}</span>
                    {#if server.latest_backup.policy_name}<span> · {server.latest_backup.policy_name}</span>{/if}
                    <span> · {relativeTime(server.latest_backup.at)}</span>
                    {#if server.latest_backup.size}<span> · {server.latest_backup.size}</span>{/if}
                  {:else}
                    <span class="muted">No backup archive recorded</span>
                  {/if}
                </span>
              </div>

              <div class="fact-row">
                <span class="fact-icon"><Clock3 size={14} /></span>
                <span class="fact-label">Sample</span>
                <span class="fact-value" class:muted={!server.sampled_at}>
                  {#if server.sampled_at}
                    {relativeTime(server.sampled_at)}
                  {:else}
                    Never sampled
                  {/if}
                  {#if server.stale}<span class="stale-tag">stale</span>{/if}
                  {#if server.source}<span class="source-tag">· {server.source}</span>{/if}
                </span>
              </div>
            </div>

            {#if server.permissions}
              <div class="perm-chips" aria-label="Granted permissions">
                {#if perms.length === 0}
                  <span class="perm-chip muted">No permissions</span>
                {:else}
                  {#each perms as perm (perm)}
                    <span class="perm-chip">{perm}</span>
                  {/each}
                {/if}
              </div>
            {/if}

            <div class="card-actions">
              <button class="btn btn-primary" onclick={() => navigate(`/mallard/servers/${server.id}/overview`)}>
                Open overview
              </button>
              <button class="btn" onclick={() => navigate(`/mallard/servers/${server.id}/console`)}>
                <TerminalSquare size={13} /> Console
              </button>
              <span class="mode-meta" title="Server type">{modeLabel(server.type)}</span>
            </div>
          </article>
        {/each}
      </div>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1240px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; line-height: 1.5; }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .loading-state { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 64px 0; color: var(--muted); font-size: 13px; }
  .center-state { min-height: 340px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 24px; gap: 7px; }
  .state-icon { width: 48px; height: 48px; display: inline-flex; align-items: center; justify-content: center; border-radius: 12px; border: 1px solid var(--border); background: var(--surface); color: var(--muted); margin-bottom: 6px; }
  .state-icon.duck { color: var(--accent); border-color: var(--accent-border); background: var(--accent-soft); }
  .state-icon.error { color: var(--danger); background: var(--danger-soft); border-color: color-mix(in srgb, var(--danger) 35%, transparent); }
  .center-state h1 { margin: 0; font-size: 18px; font-weight: 630; letter-spacing: -0.02em; }
  .center-state p { margin: 0 0 8px; max-width: 440px; color: var(--muted); font-size: 13px; line-height: 1.55; }
  .error-banner { display: flex; align-items: flex-start; gap: 7px; margin-bottom: 12px; padding: 9px 10px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 7px; background: var(--danger-soft); color: var(--danger); font-size: 12px; }
  .server-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
  .server-card { min-width: 0; display: flex; flex-direction: column; gap: 10px; padding: 13px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); }
  .card-head { display: flex; align-items: flex-start; gap: 9px; min-width: 0; }
  .server-avatar { width: 32px; height: 32px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 8px; background: var(--accent-soft); border: 1px solid var(--accent-border); color: var(--accent-bright); font-size: 13px; font-weight: 700; }
  .card-title-wrap { min-width: 0; flex: 1; display: grid; gap: 4px; }
  .card-title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; }
  .card-title-line h2 { margin: 0; font-size: 14px; font-weight: 630; letter-spacing: -0.015em; overflow-wrap: anywhere; }
  .status-pill { height: 20px; padding: 0 7px; font-size: 10.5px; }
  .status-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--faint); flex: none; }
  .status-dot.on { background: var(--accent); }
  .badge-row { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
  .type-badge, .version-badge, .world-badge { display: inline-flex; align-items: center; padding: 1px 6px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg-elevated); color: var(--muted); font-size: 10px; font-weight: 550; overflow-wrap: anywhere; }
  .type-badge { color: var(--text-soft); border-color: var(--border-strong); }
  .description { margin: 0; min-height: 18px; color: var(--muted); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
  .card-facts { display: grid; gap: 7px; padding: 9px 10px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); }
  .fact-row { display: grid; grid-template-columns: 18px 58px minmax(0, 1fr); align-items: flex-start; gap: 6px; font-size: 11.5px; line-height: 1.45; }
  .fact-icon { display: inline-flex; align-items: center; justify-content: center; color: var(--faint); padding-top: 1px; }
  .fact-label { color: var(--faint); font-weight: 560; }
  .fact-value { min-width: 0; color: var(--text-soft); overflow-wrap: anywhere; }
  .fact-value.muted { color: var(--faint); }
  .fact-value .strong { color: var(--text); font-weight: 570; }
  .fact-value .names { color: var(--muted); }
  .fact-value .reason { color: var(--faint); }
  .alert-list { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px; }
  .alert-chip { display: inline-flex; align-items: center; padding: 1px 6px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface); font-size: 10px; font-weight: 600; }
  .alert-chip.danger { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 35%, transparent); background: var(--danger-soft); }
  .alert-chip.warn { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 35%, transparent); background: var(--warn-soft); }
  .alert-chip.info { color: var(--info); border-color: color-mix(in srgb, var(--info) 30%, transparent); background: var(--info-soft); }
  .stale-tag { display: inline-flex; margin-left: 5px; padding: 0 5px; border-radius: 999px; border: 1px solid color-mix(in srgb, var(--warn) 35%, transparent); background: var(--warn-soft); color: var(--warn); font-size: 9.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em; }
  .source-tag { color: var(--faint); }
  .perm-chips { display: flex; flex-wrap: wrap; gap: 4px; }
  .perm-chip { display: inline-flex; align-items: center; padding: 1px 6px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg-elevated); color: var(--muted); font-size: 10px; font-weight: 550; }
  .perm-chip.muted { color: var(--faint); }
  .card-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: auto; padding-top: 2px; }
  .card-actions .btn { height: 28px; padding: 0 9px; font-size: 11.5px; }
  .mode-meta { margin-left: auto; color: var(--faint); font-size: 10.5px; }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .head-actions { width: 100%; }
    .server-grid { grid-template-columns: 1fr; }
  }
  @media (max-width: 420px) {
    .fact-row { grid-template-columns: 16px 52px minmax(0, 1fr); font-size: 11px; }
    .mode-meta { width: 100%; margin-left: 0; }
  }
</style>
