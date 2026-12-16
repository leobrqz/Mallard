<script lang="ts">
  import { onMount } from 'svelte';
  import {
    Activity,
    AlertTriangle,
    Archive,
    ArrowRight,
    CircleCheck,
    CircleOff,
    Clock3,
    Cpu,
    Gauge,
    HardDrive,
    Info,
    LoaderCircle,
    LockKeyhole,
    MemoryStick,
    Play,
    RefreshCw,
    RotateCcw,
    Server,
    Square,
    TerminalSquare,
    Users,
    WifiOff,
    X
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { navigate, updateQuery } from '../lib/router.svelte';
  import { themeState } from '../lib/theme.svelte';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { MeData, OverviewData, ServerRow } from '../lib/types';
  import { bytes, formatDateTime, formatTime, initials, parseLogLevel, relativeTime } from '../lib/format';

  type OverviewStatsExt = OverviewData['stats'] & {
    live_pending?: boolean;
    source?: 'live' | 'database' | null;
  };
  type OverviewDataExt = Omit<OverviewData, 'stats'> & { stats: OverviewStatsExt };

  let {
    me,
    server,
    serverId,
    range,
    selectedPlayer,
    onRefresh
  }: {
    me: MeData;
    server: ServerRow | null;
    serverId: string;
    range: string;
    selectedPlayer: string | null;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let TimelineChart = $state<any>(null);
  let data = $state<OverviewDataExt | null>(null);
  let loading = $state(true);
  let error = $state('');
  let actionBusy = $state<string | null>(null);
  let lastLoaded = $state<number>(0);
  let pollTimer: number | null = null;
  let livePendingTimer: number | null = null;
  let liveRetry = 0;
  let reqSeq = 0;

  const ranges = [
    { key: '15m', label: '15m' },
    { key: '1h', label: '1h' },
    { key: '6h', label: '6h' },
    { key: '24h', label: '24h' }
  ];

  async function load(silent = false) {
    const seq = ++reqSeq;
    if (!silent) loading = true;
    try {
      const next = await api<OverviewDataExt>(`/servers/${serverId}/overview?range=${range}`);
      if (seq !== reqSeq) return;
      data = next;
      error = '';
      lastLoaded = Date.now();
      if (next.stats?.live_pending) {
        if (liveRetry < 3) {
          liveRetry += 1;
          if (livePendingTimer === null) {
            livePendingTimer = window.setTimeout(() => {
              livePendingTimer = null;
              load(true);
            }, 700);
          }
        }
      } else {
        liveRetry = 0;
      }
    } catch (err) {
      if (seq !== reqSeq) return;
      if (!data) error = err instanceof Error ? err.message : 'Could not load server overview';
    } finally {
      if (seq === reqSeq) loading = false;
    }
  }

  $effect(() => {
    serverId;
    range;
    if (livePendingTimer !== null) {
      window.clearTimeout(livePendingTimer);
      livePendingTimer = null;
    }
    liveRetry = 0;
    load();
  });

  function onServerChanged(e: Event) {
    const detail = (e as CustomEvent<string>).detail;
    if (detail === serverId) {
      setTimeout(() => load(true), 700);
      setTimeout(() => { load(true); onRefresh(); }, 2500);
    }
  }

  onMount(() => {
    import('./TimelineChart.svelte').then((m) => {
      TimelineChart = m.default;
    });
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, 8000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
      if (livePendingTimer !== null) {
        window.clearTimeout(livePendingTimer);
        livePendingTimer = null;
      }
      window.removeEventListener('mallard-server-changed', onServerChanged);
    };
  });

  const stats = $derived(data?.stats ?? null);
  const perms = $derived(data?.permissions ?? server?.permissions ?? null);
  const running = $derived(Boolean(stats?.running));
  const canCommand = $derived(Boolean(perms?.commands));
  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const sourceLabel = $derived(
    stats?.live_pending
      ? 'refreshing live sample…'
      : stats?.source === 'live'
        ? 'live cache'
        : stats?.source === 'database'
          ? 'last Crafty sample'
          : ''
  );

  const alerts = $derived.by(() => {
    const list: { tone: 'warn' | 'danger' | 'info'; title: string; detail: string }[] = [];
    if (!data) return list;
    for (const alert of data.active_alerts ?? []) {
      list.push({
        tone: alert.severity === 'danger' ? 'danger' : 'warn',
        title: `Alert · ${alert.label}`,
        detail: `${alert.message}${alert.since ? ` · active since ${formatDateTime(alert.since)}` : ''}`
      });
    }
    if (stats?.crashed) {
      list.push({
        tone: 'danger',
        title: 'Server crashed',
        detail: 'Crafty recorded an unexpected stop. Check the console output for the last error.'
      });
    } else if (!running) {
      list.push({
        tone: 'warn',
        title: 'Server is offline',
        detail: stats?.sampled_at
          ? `Crafty's last sample was ${relativeTime(stats.sampled_at)}. Start the server to view live players and console output.`
          : 'No Crafty telemetry sample has been recorded for this server yet.'
      });
    }
    if (running && stats?.stale) {
      list.push({
        tone: 'warn',
        title: 'Telemetry is stale',
        detail: `The last live sample is from ${stats.sampled_at ? formatDateTime(stats.sampled_at) : 'an unknown time'}. The panel may have lost contact with the server or the sample is stale. Values may not reflect the current state.`
      });
    }
    if (!data.backup.latest_success) {
      list.push({
        tone: 'info',
        title: 'No completed backup recorded',
        detail: perms?.backup
          ? 'No archive exists yet. Run a backup from the Backups page to create the first recovery point.'
          : 'No archive exists yet. Your role does not have the Backup permission; ask an administrator to run or schedule one.'
      });
    }
    return list;
  });

  const selectedPlayerData = $derived(
    selectedPlayer
      ? stats?.players.find((p) => p.name.toLowerCase() === selectedPlayer.toLowerCase()) ?? null
      : null
  );

  function setRange(next: string) {
    updateQuery({ range: next }, true);
  }

  function openConsole() {
    navigate(`/mallard/servers/${serverId}/console`);
  }

  async function runAction(action: 'start_server' | 'stop_server' | 'restart_server') {
    if (!canCommand || actionBusy) return;
    if (action === 'start_server') {
      actionBusy = action;
      try {
        await api(`/servers/${serverId}/actions/start_server`, { method: 'POST' });
        toast(`Start queued for ${displayName}`, 'success');
        setTimeout(() => load(true), 900);
        setTimeout(() => { load(true); onRefresh(); }, 3000);
      } catch (err) {
        toast(err instanceof Error ? err.message : 'Could not start server', 'error');
      } finally {
        actionBusy = null;
      }
      return;
    }
    const isRestart = action === 'restart_server';
    const players = stats?.players ?? [];
    const online = stats?.online ?? 0;
    requestConfirm({
      title: isRestart ? `Restart ${displayName}?` : `Stop ${displayName}?`,
      body: isRestart
        ? 'The server will stop and start again. Connected players will be disconnected while it restarts.'
        : 'The server will be asked to stop gracefully. Connected players will be disconnected.',
      target: displayName,
      detail:
        online > 0
          ? `${online} player${online === 1 ? '' : 's'} online${players.length ? `: ${players.map((p) => p.name).join(', ')}` : ''}`
          : 'No players online right now',
      confirmLabel: isRestart ? 'Restart server' : 'Stop server',
      tone: 'danger',
      onConfirm: async () => {
        actionBusy = action;
        try {
          await api(`/servers/${serverId}/actions/${action}`, { method: 'POST' });
          toast(`${isRestart ? 'Restart' : 'Stop'} queued for ${displayName}`, 'success');
          setTimeout(() => load(true), 900);
          setTimeout(() => { load(true); onRefresh(); }, 3000);
        } finally {
          actionBusy = null;
        }
      }
    });
  }

  function openPlayer(name: string) {
    if (selectedPlayer?.toLowerCase() === name.toLowerCase()) {
      updateQuery({ player: null }, true);
    } else {
      updateQuery({ player: name }, true);
    }
  }
</script>

<svelte:head><title>{displayName} · Overview · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div class="head-copy">
        <div class="title-line">
          <h1>{displayName}</h1>
          {#if stats?.version}<span class="pill">{stats.version}</span>{/if}
          <span class="pill" class:pill-ok={running} class:pill-warn={!running}>
            {#if running}<CircleCheck size={12} />{:else}<CircleOff size={12} />{/if}
            {running ? 'Online' : 'Offline'}
          </span>
        </div>
        <p class="head-sub">
          {stats?.description ?? 'No MOTD reported'}
          {#if stats?.world_name}<span class="dot-sep">·</span> World {stats.world_name}{/if}
          {#if stats?.sampled_at}<span class="dot-sep">·</span> Sampled {relativeTime(stats.sampled_at)}{/if}
          {#if sourceLabel}<span class="dot-sep">·</span> {sourceLabel}{/if}
          {#if stats?.stale}<span class="dot-sep stale">· stale</span>{/if}
        </p>
      </div>
      <div class="head-actions">
        {#if !canCommand}
          <span class="lock-note"><LockKeyhole size={13} /> View only · Commands permission needed</span>
        {/if}
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh overview" title="Refresh">
          <RefreshCw size={15} class={loading ? 'spin' : ''} />
        </button>
        {#if running}
          <button class="btn" onclick={() => runAction('restart_server')} disabled={!canCommand || actionBusy !== null}>
            <RotateCcw size={13} /> Restart
          </button>
          <button class="btn btn-danger" onclick={() => runAction('stop_server')} disabled={!canCommand || actionBusy !== null}>
            <Square size={12} /> Stop
          </button>
        {:else}
          <button class="btn btn-primary" onclick={() => runAction('start_server')} disabled={!canCommand || actionBusy !== null}>
            {#if actionBusy === 'start_server'}<LoaderCircle size={13} class="spin" /> Queuing…{:else}<Play size={13} /> Start server{/if}
          </button>
        {/if}
      </div>
    </header>

    {#if error && !data}
      <div class="state-box error" role="alert">
        <AlertTriangle size={18} />
        <div>
          <strong>Could not load this server</strong>
          <p>{error}</p>
        </div>
        <button class="btn" onclick={() => load()}>Try again</button>
      </div>
    {:else if loading && !data}
      <div class="loading-state"><LoaderCircle size={18} class="spin" /> Loading server overview…</div>
    {:else if data}
      {#if alerts.length}
        <div class="alert-strip" aria-label="Active alerts">
          {#each alerts as alert, i (i)}
            <div class="alert-row" class:danger={alert.tone === 'danger'} class:info={alert.tone === 'info'} class:warn={alert.tone === 'warn'}>
              {#if alert.tone === 'info'}<Info size={14} />{:else}<AlertTriangle size={14} />{/if}
              <div>
                <strong>{alert.title}</strong>
                <span>{alert.detail}</span>
              </div>
            </div>
          {/each}
        </div>
      {/if}

      <section class="metrics" aria-label="Server summary">
        <div class="metric">
          <span class="metric-label"><WifiOff size={12} /> Reachability</span>
          <span class="metric-value" class:ok={running} class:off={!running}>
            {running ? 'Reachable' : 'Offline'}
          </span>
          <span class="metric-sub">{running ? (stats?.stale ? 'Last sample stale' : 'Live server ping') : 'Not accepting players'}</span>
        </div>
        <div class="metric">
          <span class="metric-label"><Users size={12} /> Players</span>
          <span class="metric-value tabular">
            {#if stats?.available && running}{stats.online}<span class="metric-dim"> / {stats.max || '—'}</span>{:else}—{/if}
          </span>
          <span class="metric-sub">{running ? 'Online now' : 'Unavailable offline'}</span>
        </div>
        <div class="metric">
          <span class="metric-label"><Gauge size={12} /> TPS / MSPT</span>
          {#if data.telemetry?.available && data.telemetry.tps && data.telemetry.tps.length > 0}
            <span class="metric-value tabular ok">{data.telemetry.tps[0].toFixed(2)} <span class="metric-dim">TPS{data.telemetry.mspt !== null && data.telemetry.mspt !== undefined ? ` · ${data.telemetry.mspt.toFixed(1)} ms` : ''}</span></span>
            <span class="metric-sub">Mallard Bridge telemetry · live Paper server</span>
          {:else}
            <span class="metric-value muted-value">Not reported</span>
            <span class="metric-sub">Needs Paper telemetry bridge</span>
          {/if}
        </div>
        <div class="metric">
          <span class="metric-label"><MemoryStick size={12} /> Process memory</span>
          <span class="metric-value tabular">{stats?.available ? bytes(stats.mem_bytes) : '—'}</span>
          <span class="metric-sub">{stats?.available ? `${stats.mem_percent?.toFixed(1) ?? '0'}% of host RAM` : 'No sample'}</span>
        </div>
        <div class="metric">
          <span class="metric-label"><Cpu size={12} /> Process CPU</span>
          <span class="metric-value tabular">{stats?.available ? `${stats.cpu?.toFixed(1) ?? '0'}%` : '—'}</span>
          <span class="metric-sub">Crafty process sample</span>
        </div>
        <div class="metric">
          <span class="metric-label"><Archive size={12} /> Latest backup</span>
          <span class="metric-value" class:sm={Boolean(data.backup.latest_success)}>
            {data.backup.latest_success ? data.backup.latest_success.name : 'None yet'}
          </span>
          <span class="metric-sub">
            {data.backup.latest_success
              ? `${data.backup.latest_success.policy_name ? data.backup.latest_success.policy_name + ' · ' : ''}${data.backup.latest_success.size ? data.backup.latest_success.size + ' · ' : ''}${formatDateTime(data.backup.latest_success.at)}`
              : data.backup.configured.length
                ? `Policy status: ${data.backup.configured[0].status}`
                : 'No backup policy'}
          </span>
        </div>
      </section>

      <div class="grid-main">
        <div class="col-primary">
          <section class="section">
            <div class="section-head">
              <div>
                <h2><Activity size={15} /> Performance timeline</h2>
                <p class="section-sub">
                  Real Crafty samples · process CPU and players online
                  {#if stats?.sampled_at}· last sample {formatTime(stats.sampled_at)}{/if}
                </p>
              </div>
              <div class="head-tools">
                <button class="link-btn" onclick={() => navigate(`/mallard/servers/${serverId}/performance${range && range !== '1h' ? `?range=${range}` : ''}`)}>Open Performance <ArrowRight size={12} /></button>
                <div class="range-tabs" role="tablist" aria-label="Timeline range">
                  {#each ranges as r (r.key)}
                    <button
                      class="range-tab"
                      class:active={range === r.key}
                      role="tab"
                      aria-selected={range === r.key}
                      onclick={() => setRange(r.key)}
                    >{r.label}</button>
                  {/each}
                </div>
              </div>
            </div>
            {#if data.history.points.length === 0}
              <div class="empty-chart">
                <Activity size={18} />
                <div>
                  <strong>No samples in this range yet</strong>
                  <p>Crafty records a server sample every 30 seconds while the backend runs. Values will appear here after the next sample.</p>
                </div>
              </div>
            {:else}
              {#if TimelineChart}
                <TimelineChart points={data.history.points} theme={themeState.theme} range={range} />
                {#if data.history.points.length === 1}
                  <p class="chart-note"><Clock3 size={12} /> Only one sample so far — the line appears after the next 30-second sample.</p>
                {:else}
                  <p class="chart-note"><Clock3 size={12} /> {data.history.points.length} samples · gaps break the line when the server is offline · source: Crafty server statistics</p>
                {/if}
              {:else}
                <div class="empty-chart"><Activity size={18} /><div><strong>Loading chart…</strong><p>Chart modules load on demand; the rest of the page is already usable.</p></div></div>
              {/if}
            {/if}
          </section>

          <section class="section">
            <div class="section-head">
              <div>
                <h2><TerminalSquare size={15} /> Recent console</h2>
                <p class="section-sub">
                  {data.logs_allowed
                    ? 'Latest lines from the server output buffer or log file'
                    : 'Console access is restricted for your role'}
                </p>
              </div>
              {#if data.logs_allowed}
                <button class="link-btn" onclick={openConsole}>Open console <ArrowRight size={13} /></button>
              {/if}
            </div>
            {#if !data.logs_allowed}
              <div class="empty-chart">
                <LockKeyhole size={17} />
                <div>
                  <strong>Logs are not shared with this account</strong>
                  <p>An administrator can grant the Logs or Terminal permission for this server in a Crafty role.</p>
                </div>
              </div>
            {:else if data.recent_logs.length === 0}
              <div class="empty-chart">
                <TerminalSquare size={17} />
                <div>
                  <strong>No console output yet</strong>
                  <p>{running ? 'Waiting for the server to write to the console.' : 'Start the server to begin receiving console output.'}</p>
                </div>
              </div>
            {:else}
              <div class="log-preview mono scroll-thin" aria-label="Recent console lines">
                {#each data.recent_logs.slice(-12) as line, i (i)}
                  {@const level = parseLogLevel(line)}
                  <div class="log-line" class:err={level === 'error'} class:warn={level === 'warn'} class:debug={level === 'debug'}>
                    {line}
                  </div>
                {/each}
              </div>
            {/if}
          </section>
        </div>

        <aside class="col-side">
          <section class="section side-section">
            <div class="section-head compact">
              <div>
                <h2><Users size={15} /> Players online</h2>
                <p class="section-sub">
                  {running ? `${stats?.online ?? 0} of ${stats?.max ?? 0}` : 'Unavailable while offline'}
                </p>
              </div>
              <button class="link-btn" onclick={() => navigate(`/mallard/servers/${serverId}/players`)}>Manage <ArrowRight size={12} /></button>
            </div>
            {#if !running}
              <div class="side-empty">
                <CircleOff size={16} />
                <p>The server is offline. Player names and samples will appear when it is running.</p>
              </div>
            {:else if (stats?.players.length ?? 0) === 0}
              <div class="side-empty">
                <Users size={16} />
                <p>No players online right now. Names come from the live server ping; no demo names are invented.</p>
              </div>
            {:else}
              <ul class="player-list">
                {#each stats?.players ?? [] as player (player.name)}
                  <li>
                    <button class="player-row" class:selected={selectedPlayer?.toLowerCase() === player.name.toLowerCase()} onclick={() => openPlayer(player.name)}>
                      <span class="player-avatar">{initials(player.name)}</span>
                      <span class="player-copy">
                        <span class="player-name">{player.name}</span>
                        <span class="player-id mono">{player.id ? player.id.replace(/-/g, '').slice(0, 12) : 'no uuid in ping'}</span>
                      </span>
                      <span class="online-dot" title="Online"></span>
                    </button>
                  </li>
                {/each}
              </ul>
            {/if}
            {#if selectedPlayer}
              <div class="player-detail">
                <div class="detail-head">
                  <span>Selected player</span>
                  <button class="icon-btn" onclick={() => updateQuery({ player: null }, true)} aria-label="Close player detail"><X size={13} /></button>
                </div>
                {#if selectedPlayerData}
                  <strong>{selectedPlayerData.name}</strong>
                  <span class="mono">{selectedPlayerData.id ?? 'UUID not included in the ping sample'}</span>
                  <p>Online according to the latest live ping. Session history, playtime and moderation arrive with the Players section.</p>
                {:else}
                  <strong>{selectedPlayer}</strong>
                  <p>This player is not in the current online sample{running ? '.' : ' because the server is offline.'}</p>
                {/if}
              </div>
            {/if}
          </section>

          <section class="section side-section">
            <div class="section-head compact">
              <div>
                <h2><Archive size={15} /> Backup policy</h2>
                <p class="section-sub">Status recorded by Crafty</p>
              </div>
            </div>
            {#if data.backup.configured.length === 0}
              <div class="side-empty">
                <Archive size={16} />
                <p>No backup policy is configured for this server.</p>
              </div>
            {:else}
              <ul class="backup-list">
                {#each data.backup.configured as backup (backup.name)}
                  <li>
                    <span class="backup-name">{backup.name}</span>
                    <span class="pill" class:pill-ok={backup.status.toLowerCase() === 'success'}>{backup.status}</span>
                  </li>
                {/each}
              </ul>
            {/if}
            {#if perms?.backup}
              <button class="link-btn small" onclick={() => navigate(`/mallard/servers/${serverId}/backups`)}>
                Open Backups <ArrowRight size={12} />
              </button>
            {:else}
              <button class="link-btn small" onclick={() => navigate(`/mallard/servers/${serverId}/backups`)}>
                Manage backups <ArrowRight size={12} />
              </button>
            {/if}
          </section>

          <section class="section side-section">
            <div class="section-head compact">
              <div>
                <h2><Server size={15} /> Host snapshot</h2>
                <p class="section-sub">Host values, separate from the Java process</p>
              </div>
            </div>
            {#if data.host}
              <dl class="host-list">
                <div>
                  <dt><Cpu size={12} /> Host CPU</dt>
                  <dd class="tabular">{data.host.cpu_usage !== null ? `${data.host.cpu_usage}%` : '—'} <span>{data.host.cpu_cores ?? '—'} cores</span></dd>
                </div>
                <div>
                  <dt><MemoryStick size={12} /> Host memory</dt>
                  <dd class="tabular">{data.host.mem_percent !== null ? `${data.host.mem_percent}%` : '—'} <span>{data.host.mem_usage ?? '—'} / {data.host.mem_total ?? '—'}</span></dd>
                </div>
                <div>
                  <dt><HardDrive size={12} /> Last host sample</dt>
                  <dd class="tabular">{formatTime(data.host.sampled_at)}</dd>
                </div>
              </dl>
            {:else}
              <div class="side-empty"><p>No host statistics have been recorded yet.</p></div>
            {/if}
          </section>
        </aside>
      </div>
    {/if}
  </div>
</div>

<style>
  .page-scroll {
    height: 100%;
    overflow-y: auto;
    overflow-x: hidden;
  }
  .page {
    max-width: 1280px;
    margin: 0 auto;
    padding: 22px 26px 40px;
  }
  .page-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
    padding-bottom: 16px;
  }
  .title-line {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }
  h1 {
    margin: 0 4px 0 0;
    font-size: 21px;
    line-height: 1.2;
    font-weight: 630;
    letter-spacing: -0.03em;
  }
  .head-sub {
    margin: 5px 0 0;
    color: var(--muted);
    font-size: 12px;
  }
  .dot-sep {
    margin: 0 6px;
    color: var(--faint);
  }
  .stale {
    color: var(--warn);
  }
  .head-actions {
    display: flex;
    align-items: center;
    gap: 7px;
    flex: none;
    padding-top: 2px;
  }
  .lock-note {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin-right: 2px;
    color: var(--muted);
    font-size: 11.5px;
  }
  .alert-strip {
    display: grid;
    gap: 1px;
    margin-bottom: 16px;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
    background: var(--border);
  }
  .alert-row {
    display: flex;
    align-items: flex-start;
    gap: 9px;
    padding: 9px 11px;
    background: var(--surface);
    color: var(--text-soft);
    font-size: 12px;
  }
  .alert-row :global(svg) {
    margin-top: 1px;
    flex: none;
  }
  .alert-row strong {
    font-weight: 600;
    margin-right: 6px;
  }
  .alert-row span {
    color: var(--muted);
  }
  .alert-row.warn {
    background: color-mix(in srgb, var(--warn) 8%, var(--surface));
  }
  .alert-row.warn :global(svg) {
    color: var(--warn);
  }
  .alert-row.danger {
    background: color-mix(in srgb, var(--danger) 9%, var(--surface));
  }
  .alert-row.danger :global(svg) {
    color: var(--danger);
  }
  .alert-row.info :global(svg) {
    color: var(--info);
  }
  .metrics {
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    border-top: 1px solid var(--border);
    border-bottom: 1px solid var(--border);
    margin-bottom: 22px;
  }
  .metric {
    display: grid;
    gap: 3px;
    padding: 12px 14px 12px 0;
    margin-right: 14px;
    border-right: 1px solid var(--border);
    min-width: 0;
  }
  .metric:last-child {
    border-right: none;
    margin-right: 0;
    padding-right: 0;
  }
  .metric-label {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--muted);
    font-size: 11px;
    font-weight: 550;
    white-space: nowrap;
  }
  .metric-value {
    font-size: 18px;
    line-height: 1.25;
    font-weight: 610;
    letter-spacing: -0.025em;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .metric-value.ok {
    color: var(--accent-bright);
  }
  .metric-value.off {
    color: var(--muted);
  }
  .metric-value.muted-value {
    color: var(--muted);
    font-size: 15px;
    font-weight: 540;
  }
  .metric-value.sm {
    font-size: 14px;
    font-weight: 570;
  }
  .metric-dim {
    color: var(--faint);
    font-weight: 480;
  }
  .metric-sub {
    color: var(--faint);
    font-size: 10.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .grid-main {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 306px;
    gap: 0;
  }
  .col-primary {
    min-width: 0;
    padding-right: 24px;
  }
  .col-side {
    border-left: 1px solid var(--border);
    padding-left: 22px;
    min-width: 0;
  }
  .section {
    padding-bottom: 22px;
  }
  .section-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 10px;
  }
  .section-head.compact {
    margin-bottom: 8px;
  }
  h2 {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 0;
    font-size: 13px;
    font-weight: 620;
    letter-spacing: -0.01em;
  }
  h2 :global(svg) {
    color: var(--muted);
  }
  .section-sub {
    margin: 3px 0 0;
    color: var(--muted);
    font-size: 11.5px;
  }
  .head-tools {
    display: flex;
    align-items: center;
    gap: 12px;
    flex: none;
  }
  .range-tabs {
    display: inline-flex;
    padding: 2px;
    border: 1px solid var(--border);
    border-radius: 7px;
    background: var(--bg-elevated);
    flex: none;
  }
  .range-tab {
    height: 23px;
    padding: 0 8px;
    border: none;
    border-radius: 5px;
    background: transparent;
    color: var(--muted);
    font-size: 11px;
    font-weight: 570;
    font-variant-numeric: tabular-nums;
  }
  .range-tab:hover {
    color: var(--text);
  }
  .range-tab.active {
    background: var(--surface-active);
    color: var(--text);
    box-shadow: inset 0 0 0 1px var(--border-strong);
  }
  .chart-note {
    display: flex;
    align-items: center;
    gap: 5px;
    margin: 6px 0 0;
    color: var(--faint);
    font-size: 10.5px;
  }
  .empty-chart {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    padding: 18px 14px;
    border: 1px dashed var(--border-strong);
    border-radius: 8px;
    color: var(--muted);
  }
  .empty-chart :global(svg) {
    flex: none;
    margin-top: 1px;
  }
  .empty-chart strong {
    display: block;
    color: var(--text-soft);
    font-size: 12.5px;
    font-weight: 600;
  }
  .empty-chart p {
    margin: 3px 0 0;
    font-size: 12px;
    line-height: 1.5;
  }
  .log-preview {
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg-elevated);
    padding: 8px 0;
    max-height: 220px;
    overflow: auto;
    font-size: 11.5px;
    line-height: 1.65;
    color: var(--log-info);
  }
  .log-line {
    padding: 0 11px;
    white-space: pre;
    min-width: max-content;
  }
  .log-line.warn {
    color: var(--log-warn);
  }
  .log-line.err {
    color: var(--log-error);
  }
  .log-line.debug {
    color: var(--log-debug);
  }
  .link-btn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    border: none;
    background: transparent;
    padding: 0;
    color: var(--accent-bright);
    font-size: 12px;
    font-weight: 550;
    white-space: nowrap;
  }
  .link-btn:hover {
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .link-btn.small {
    margin-top: 10px;
    font-size: 11.5px;
  }
  .side-section {
    padding: 0 0 18px;
    margin-bottom: 18px;
    border-bottom: 1px solid var(--border);
  }
  .side-section:last-child {
    border-bottom: none;
    margin-bottom: 0;
  }
  .side-empty {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    color: var(--muted);
    font-size: 12px;
    line-height: 1.5;
  }
  .side-empty :global(svg) {
    flex: none;
    margin-top: 1px;
    color: var(--faint);
  }
  .side-empty p {
    margin: 0;
  }
  .player-list,
  .backup-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: 3px;
  }
  .player-row {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 5px 6px;
    border: 1px solid transparent;
    border-radius: 7px;
    background: transparent;
    text-align: left;
  }
  .player-row:hover,
  .player-row.selected {
    background: var(--surface-hover);
    border-color: var(--border);
  }
  .player-avatar {
    width: 26px;
    height: 26px;
    flex: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 6px;
    background: var(--surface-active);
    border: 1px solid var(--border-strong);
    color: var(--text-soft);
    font-size: 10px;
    font-weight: 650;
  }
  .player-copy {
    min-width: 0;
    flex: 1;
    display: grid;
  }
  .player-name {
    font-size: 12.5px;
    font-weight: 570;
  }
  .player-id {
    color: var(--faint);
    font-size: 10px;
  }
  .online-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
  }
  .player-detail {
    margin-top: 9px;
    padding: 10px 11px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg-elevated);
    display: grid;
    gap: 3px;
    font-size: 12px;
  }
  .detail-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    color: var(--faint);
    font-size: 10.5px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
  }
  .detail-head .icon-btn {
    width: 22px;
    height: 22px;
  }
  .player-detail strong {
    font-size: 13px;
  }
  .player-detail .mono {
    color: var(--muted);
    font-size: 10.5px;
    word-break: break-all;
  }
  .player-detail p {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 11.5px;
    line-height: 1.5;
  }
  .backup-list li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 6px 0;
    border-bottom: 1px solid var(--border);
    font-size: 12px;
  }
  .backup-list li:last-child {
    border-bottom: none;
  }
  .backup-name {
    color: var(--text-soft);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .host-list {
    margin: 0;
    display: grid;
    gap: 9px;
  }
  .host-list div {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    font-size: 12px;
  }
  .host-list dt {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--muted);
    white-space: nowrap;
  }
  .host-list dd {
    margin: 0;
    font-weight: 570;
    text-align: right;
  }
  .host-list dd span {
    color: var(--faint);
    font-weight: 450;
    font-size: 11px;
  }
  .state-box {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    padding: 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
  }
  .state-box.error {
    border-color: color-mix(in srgb, var(--danger) 40%, transparent);
  }
  .state-box p {
    margin: 3px 0 0;
    color: var(--muted);
    font-size: 12px;
  }
  .state-box .btn {
    margin-left: auto;
  }
  .loading-state {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 40px 0;
    color: var(--muted);
    font-size: 13px;
  }
  .spin {
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
  @media (max-width: 1120px) {
    .metrics {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .metric:nth-child(3) {
      border-right: none;
      margin-right: 0;
    }
    .metric:nth-child(-n + 3) {
      border-bottom: 1px solid var(--border);
    }
    .metric:nth-child(4) {
      padding-top: 12px;
    }
  }
  @media (max-width: 900px) {
    .grid-main {
      grid-template-columns: 1fr;
    }
    .col-primary {
      padding-right: 0;
    }
    .col-side {
      border-left: none;
      border-top: 1px solid var(--border);
      padding-left: 0;
      padding-top: 20px;
    }
  }
  @media (max-width: 680px) {
    .page {
      padding: 16px 14px 32px;
    }
    .page-head {
      flex-direction: column;
      gap: 12px;
    }
    .head-actions {
      width: 100%;
      flex-wrap: wrap;
      padding-top: 0;
    }
    .lock-note {
      width: 100%;
    }
    .metrics {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .metric {
      padding: 11px 12px 11px 0;
      margin-right: 12px;
      border-bottom: 1px solid var(--border);
    }
    .metric:nth-child(3) {
      border-right: 1px solid var(--border);
      margin-right: 12px;
    }
    .metric:nth-child(2n) {
      border-right: none;
      margin-right: 0;
    }
    .metric:nth-child(n + 5) {
      border-bottom: none;
    }
    .alert-row strong {
      display: block;
      margin-bottom: 2px;
    }
    .section-head {
      flex-wrap: wrap;
    }
  }
</style>
