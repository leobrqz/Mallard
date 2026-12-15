<script lang="ts">
  import { onMount } from 'svelte';
  import {
    Activity,
    AlertTriangle,
    ArrowRight,
    Clock3,
    Cpu,
    ExternalLink,
    Gauge,
    Info,
    LoaderCircle,
    MemoryStick,
    Play,
    RefreshCw,
    TerminalSquare,
    Users,
    Zap
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { navigate, updateQuery } from '../lib/router.svelte';
  import { themeState } from '../lib/theme.svelte';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { HistoryData, OverviewData, ServerRow, SparkData } from '../lib/types';
  import { bytes, formatTime, parseLogLevel, relativeTime } from '../lib/format';

  let {
    server,
    serverId,
    range,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    range: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let PerformanceChart = $state<any>(null);
  let data = $state<OverviewData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let pollTimer: number | null = null;
  let spark = $state<SparkData | null>(null);
  let sparkLoading = $state(false);
  let sparkError = $state('');
  let sparkBusy = $state(false);
  let sparkTimeout = $state(30);
  let sparkCheckTimer: number | null = null;
  let sparkWatchUntil = 0;
  let hist = $state<HistoryData | null>(null);
  let histRange = $state('1h');
  let histLoading = $state(false);
  let histError = $state('');
  const histRanges = ['15m', '1h', '6h', '24h', '7d', '30d'];

  const ranges = [
    { key: '15m', label: '15m' },
    { key: '1h', label: '1h' },
    { key: '6h', label: '6h' },
    { key: '24h', label: '24h' }
  ];

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      const next = await api<OverviewData>(`/servers/${serverId}/overview?range=${range}`);
      data = next;
      error = '';
    } catch (err) {
      if (!data) error = err instanceof Error ? err.message : 'Could not load performance data';
    } finally {
      loading = false;
    }
  }

  async function loadSpark(silent = false) {
    if (!silent) sparkLoading = true;
    try {
      spark = await api<SparkData>(`/servers/${serverId}/spark`);
      sparkError = '';
    } catch (err) {
      if (!spark) sparkError = err instanceof Error ? err.message : 'Could not load spark status';
    } finally {
      sparkLoading = false;
    }
  }

  $effect(() => {
    serverId;
    range;
    load();
  });

  $effect(() => {
    serverId;
    spark = null;
    sparkError = '';
    sparkWatchUntil = 0;
    loadSpark();
  });

  async function loadHist(silent = false) {
    if (!silent) histLoading = true;
    try {
      hist = await api<HistoryData>(`/servers/${serverId}/history?range=${histRange}`);
      histError = '';
    } catch (err) {
      if (!hist) histError = err instanceof Error ? err.message : 'Could not load retained history';
    } finally {
      histLoading = false;
    }
  }

  $effect(() => {
    serverId;
    histRange;
    hist = null;
    histError = '';
    loadHist();
  });

  function startSpark() {
    if (!spark || sparkBusy) return;
    if (!spark.permissions.commands) {
      toast('Starting a spark profiler session requires the Commands permission', 'error');
      return;
    }
    if (!spark.server_running) {
      toast('Start the server before starting a spark profiler session', 'error');
      return;
    }
    if (!spark.available) {
      toast(spark.reason || 'spark is unavailable', 'error');
      return;
    }
    if (spark.running) {
      toast('A spark profiler session is already running', 'error');
      return;
    }
    const timeout = Number(sparkTimeout);
    const targetName = name;
    requestConfirm({
      title: `Start a spark profiling session on ${targetName}?`,
      body: 'spark samples server threads for the chosen duration and uploads the report to spark.lucko.me, an external service, when the session completes. Profiling can add slight overhead. Review plugins/spark/config.json and do not start if you cannot share stack traces outside this host.',
      target: targetName,
      detail: `Timeout ${timeout}s · ${spark.source === 'plugin' ? 'spark plugin' : spark.source === 'configured' ? 'spark configured' : 'bundled profiler'} · report link retained here after upload`,
      confirmLabel: 'Start profiling',
      tone: 'danger',
      onConfirm: async () => {
        sparkBusy = true;
        sparkError = '';
        try {
          await api(`/servers/${serverId}/spark/profile`, {
            method: 'POST',
            body: JSON.stringify({ timeout_seconds: timeout })
          });
          sparkWatchUntil = Date.now() + (timeout + 25) * 1000;
          toast(`spark profiling queued for ${timeout}s`, 'success');
          setTimeout(() => loadSpark(true), 700);
        } catch (err) {
          sparkError = err instanceof Error ? err.message : 'Could not start spark profiling';
          throw err;
        } finally {
          sparkBusy = false;
        }
      }
    });
  }

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) setTimeout(() => load(true), 900);
  }

  onMount(() => {
    import('./PerformanceChart.svelte').then((m) => {
      PerformanceChart = m.default;
    });
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') {
        load(true);
        loadHist(true);
      }
    }, 10000);
    sparkCheckTimer = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      if (spark?.running || Date.now() < sparkWatchUntil) loadSpark(true);
    }, 2000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
      if (sparkCheckTimer) window.clearInterval(sparkCheckTimer);
      window.removeEventListener('mallard-server-changed', onServerChanged);
    };
  });

  const stats = $derived(data?.stats ?? null);
  const running = $derived(Boolean(stats?.running));
  const points = $derived(data?.history.points ?? []);
  const name = $derived(data?.server.name ?? server?.name ?? 'Server');
  const warningLines = $derived.by(() => {
    const lines = data?.recent_logs ?? [];
    return lines
      .map((text) => ({ text, level: parseLogLevel(text) }))
      .filter((l) => l.level === 'warn' || l.level === 'error')
      .slice(-12);
  });

  function setRange(next: string) {
    updateQuery({ range: next }, true);
  }
</script>

<svelte:head><title>{name} · Performance · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Performance</h1>
          <span class="pill">{name}</span>
          <span class="pill" class:pill-ok={running} class:pill-warn={!running}>{running ? 'Online' : 'Offline'}</span>
        </div>
        <p class="head-sub">
          Real Crafty server statistics · process CPU, memory and players aligned on one time axis
          {#if stats?.sampled_at}<span class="dot-sep">·</span> last sample {relativeTime(stats.sampled_at)}{/if}
        </p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh performance" title="Refresh">
          <RefreshCw size={15} class={loading ? 'spin' : ''} />
        </button>
        <button class="btn" onclick={() => navigate(`/mallard/servers/${serverId}/console`)}>
          <TerminalSquare size={13} /> Open console
        </button>
      </div>
    </header>

    {#if error && !data}
      <div class="state-box" role="alert"><AlertTriangle size={17} /><div><strong>Could not load performance data</strong><p>{error}</p></div></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading performance samples…</div>
    {:else if data}
      <section class="metrics" aria-label="Current performance snapshot">
        <div class="metric">
          <span class="label"><Cpu size={12} /> Process CPU</span>
          <span class="value tabular">{stats?.available ? `${stats.cpu?.toFixed(1) ?? '0'}%` : '—'}</span>
          <span class="sub">Crafty process sample</span>
        </div>
        <div class="metric">
          <span class="label"><MemoryStick size={12} /> Process memory</span>
          <span class="value tabular">{stats?.available ? bytes(stats.mem_bytes) : '—'}</span>
          <span class="sub">{stats?.available ? `${stats.mem_percent?.toFixed(1) ?? '0'}% of host RAM` : 'No sample'}</span>
        </div>
        <div class="metric">
          <span class="label"><Users size={12} /> Players</span>
          <span class="value tabular">{running ? `${stats?.online ?? 0} / ${stats?.max ?? 0}` : '—'}</span>
          <span class="sub">{running ? 'From live ping' : 'Unavailable offline'}</span>
        </div>
        <div class="metric">
          <span class="label"><Gauge size={12} /> TPS / MSPT</span>
          <span class="value muted">Not reported</span>
          <span class="sub">Requires Paper telemetry</span>
        </div>
        <div class="metric">
          <span class="label"><Activity size={12} /> GC · entities · chunks</span>
          <span class="value muted">Not collected</span>
          <span class="sub">Next stage with retention store</span>
        </div>
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Activity size={15} /> Performance timeline</h2>
            <p class="sub">
              Process CPU %, process memory % (left axis) and players online (right axis). Missing samples stay as gaps, never zero.
            </p>
          </div>
          <div class="range-tabs" role="tablist" aria-label="Timeline range">
            {#each ranges as r (r.key)}
              <button class="range-tab" class:active={range === r.key} role="tab" aria-selected={range === r.key} onclick={() => setRange(r.key)}>{r.label}</button>
            {/each}
          </div>
        </div>
        {#if points.length === 0}
          <div class="empty">
            <Activity size={18} />
            <div>
              <strong>No samples in this range yet</strong>
              <p>Crafty records a server sample every 30 seconds while the backend runs. The timeline fills after the next sample.</p>
            </div>
          </div>
        {:else if PerformanceChart}
          <div class="chart-box">
            <PerformanceChart {points} theme={themeState.theme} {range} />
          </div>
          <p class="chart-note">
            <Clock3 size={12} /> {points.length} samples · {ranges.find((r) => r.key === range)?.label ?? range} · source: Crafty server statistics
            {#if stats?.stale}<span class="stale">· latest sample is stale</span>{/if}
          </p>
        {:else}
          <div class="empty"><LoaderCircle size={17} class="spin" /><div><strong>Loading chart modules…</strong><p>The performance data is ready; chart modules load on demand.</p></div></div>
        {/if}
      </section>

      <section class="section retained-section">
        <div class="section-head">
          <div>
            <h2><Clock3 size={15} /> Retained history · Mallard store</h2>
            <p class="sub">
              Separate bounded SQLite metrics store with 15m, 1h, 6h, 24h, 7d and 30d ranges. Older ranges average into buckets; missing samples stay as gaps, never zero.
            </p>
          </div>
          <div class="range-tabs" role="tablist" aria-label="Retained history range">
            {#each histRanges as r (r)}
              <button class="range-tab" class:active={histRange === r} role="tab" aria-selected={histRange === r} onclick={() => (histRange = r)}>{r}</button>
            {/each}
          </div>
        </div>
        {#if histError && !hist}
          <div class="empty compact error"><AlertTriangle size={16} /><div><strong>Could not load retained history</strong><p>{histError}</p></div></div>
        {:else if histLoading && !hist}
          <div class="loading"><LoaderCircle size={16} class="spin" /> Loading retained samples…</div>
        {:else if hist}
          {#if hist.points.length === 0}
            <div class="empty">
              <Clock3 size={18} />
              <div>
                <strong>No retained samples in this {histRange} range yet</strong>
                <p>Mallard's background collector records a host and per-server sample every {hist.sample_interval_seconds ?? 30}s and keeps {hist.retention_days ?? 30} days. New samples appear here automatically.</p>
              </div>
            </div>
          {:else if PerformanceChart}
            <div class="chart-box">
              <PerformanceChart points={hist.points} theme={themeState.theme} range={histRange} />
            </div>
          {:else}
            <div class="empty"><LoaderCircle size={17} class="spin" /><div><strong>Loading chart modules…</strong><p>The retained samples are ready; chart modules load on demand.</p></div></div>
          {/if}
          {#if hist.points.length > 0}
            <p class="chart-note">
              <Clock3 size={12} /> {hist.points.length} buckets from {hist.samples} samples · {histRange} · bucket {hist.bucket_seconds}s · source: Mallard retention store
              {#if hist.oldest_sample}<span>· oldest retained {formatTime(hist.oldest_sample)}</span>{/if}
            </p>
          {/if}
        {/if}
      </section>

      <section class="spark-card">
        <div class="section-head">
          <div>
            <h2><Zap size={15} /> spark profiler diagnostics</h2>
            <p class="sub">Start an authorized profiling session and keep report references with this server. Detection uses real plugin files and server logs; links come only from spark's own uploaded report URLs.</p>
          </div>
          <div class="spark-pills">
            {#if spark}
              <span class="pill" class:pill-ok={spark.available} class:pill-warn={!spark.available}>{spark.available ? (spark.source === 'plugin' ? 'spark plugin' : spark.source === 'configured' ? 'spark configured' : 'spark bundled') : 'Not detected'}</span>
              {#if spark.running}<span class="pill pill-info"><LoaderCircle size={11} class="spin" /> Profiling</span>{/if}
            {/if}
            <button class="icon-btn" onclick={() => loadSpark(true)} aria-label="Refresh spark status" title="Refresh spark status"><RefreshCw size={14} class={sparkLoading ? 'spin' : ''} /></button>
          </div>
        </div>
        {#if sparkError && !spark}
          <div class="empty compact error"><AlertTriangle size={16} /><div><strong>Could not load spark status</strong><p>{sparkError}</p></div></div>
        {:else if sparkLoading && !spark}
          <div class="loading"><LoaderCircle size={16} class="spin" /> Checking spark profiler…</div>
        {:else if spark}
          <div class="spark-layout">
            <div class="spark-main">
              {#if !spark.available}
                <div class="empty compact">
                  <Info size={16} />
                  <div><strong>spark profiler is not available on this server</strong><p>{spark.reason}</p></div>
                </div>
              {:else}
                <p class="spark-reason"><Info size={13} /> {spark.reason}. Server is {spark.server_running ? 'online' : 'offline'}.</p>
                {#if spark.running && spark.active}
                  <div class="spark-active" role="status">
                    <div class="spark-active-head">
                      <span><LoaderCircle size={13} class="spin" /> <strong>Profiling in progress</strong></span>
                      <span class="tabular">{spark.active.remaining_seconds}s remaining{spark.active.wrapping_up ? ' · uploading soon' : ''}</span>
                    </div>
                    <div class="spark-bar"><span style={`width:${Math.min(100, Math.round((spark.active.elapsed_seconds / Math.max(1, spark.active.timeout_seconds)) * 100))}%`}></span></div>
                    <small>Started {formatTime(spark.active.started_at)} · timeout {spark.active.timeout_seconds}s · uploads to spark.lucko.me, then the report link is retained below.</small>
                  </div>
                {/if}
                <div class="spark-controls">
                  <label class="spark-timeout">
                    <span>Session timeout</span>
                    <select bind:value={sparkTimeout} disabled={sparkBusy || spark.running}>
                      <option value={30}>30 seconds</option>
                      <option value={45}>45 seconds</option>
                      <option value={60}>60 seconds</option>
                      <option value={90}>90 seconds</option>
                      <option value={120}>120 seconds</option>
                    </select>
                  </label>
                  <button class="btn btn-primary" onclick={startSpark} disabled={sparkBusy || spark.running || !spark.server_running || !spark.permissions.commands}>
                    {#if sparkBusy}<LoaderCircle size={13} class="spin" /> Starting…{:else}<Play size={13} /> Start spark profile{/if}
                  </button>
                </div>
                {#if !spark.permissions.commands}
                  <p class="spark-hint"><Info size={12} /> Starting a profiling session requires the Commands permission on this server; report links remain visible read-only.</p>
                {:else if !spark.server_running}
                  <p class="spark-hint"><Info size={12} /> Start the server from Overview before profiling; the server must be online to run spark.</p>
                {:else if spark.running}
                  <p class="spark-hint"><Info size={12} /> One session runs at a time. The report link appears below automatically when upload finishes.</p>
                {/if}
                {#if sparkError}<div class="spark-error" role="alert"><AlertTriangle size={13} /><span>{sparkError}</span></div>{/if}
                <p class="spark-warning"><AlertTriangle size={13} /> {spark.external_notice}</p>
              {/if}
            </div>
            <div class="spark-side">
              <div class="spark-side-head"><strong>Retained reports</strong><span class="pill">{spark.reports.length}</span></div>
              {#if spark.reports.length === 0}
                <p class="spark-empty">No spark report links retained yet. Links are discovered from the server log after a profiling session uploads and kept in a bounded per-server list.</p>
              {:else}
                <ul class="spark-reports">
                  {#each spark.reports as report (report.url)}
                    <li>
                      <a href={report.url} target="_blank" rel="noopener noreferrer"><span class="mono">{report.id}</span><ExternalLink size={11} /></a>
                      <small>{report.created_at ? relativeTime(report.created_at) : 'time unknown'} · {report.source}</small>
                    </li>
                  {/each}
                </ul>
              {/if}
            </div>
          </div>
        {/if}
      </section>

      <div class="two-col">
        <section class="section">
          <div class="section-head">
            <div>
              <h2><AlertTriangle size={15} /> Recent warnings and errors</h2>
              <p class="sub">From Crafty's recent console buffer ({data.recent_logs.length} lines) — full log/metric correlation needs the retention store.</p>
            </div>
            <button class="link-btn" onclick={() => navigate(`/mallard/servers/${serverId}/console`)}>Open console <ArrowRight size={13} /></button>
          </div>
          {#if warningLines.length === 0}
            <div class="empty compact">
              <Info size={16} />
              <div><strong>No warning or error lines in the recent buffer</strong><p>New warnings will appear here on the next refresh.</p></div>
            </div>
          {:else}
            <div class="event-list mono scroll-thin">
              {#each warningLines as line, i (i)}
                <div class="event-row" class:error={line.level === 'error'} class:warn={line.level === 'warn'}>
                  <span class="event-tag">{line.level}</span>
                  <span class="event-text">{line.text}</span>
                </div>
              {/each}
            </div>
          {/if}
        </section>

        <section class="section side">
          <div class="section-head">
            <div>
              <h2><MemoryStick size={15} /> Host snapshot</h2>
              <p class="sub">Host values are kept separate from the Java process</p>
            </div>
          </div>
          {#if data.host}
            <dl class="host">
              <div><dt>Host CPU</dt><dd class="tabular">{data.host.cpu_usage !== null ? `${data.host.cpu_usage}%` : '—'} <span>{data.host.cpu_cores ?? '—'} cores</span></dd></div>
              <div><dt>Host memory</dt><dd class="tabular">{data.host.mem_percent !== null ? `${data.host.mem_percent}%` : '—'} <span>{data.host.mem_usage ?? '—'} / {data.host.mem_total ?? '—'}</span></dd></div>
              <div><dt>Last host sample</dt><dd class="tabular">{formatTime(data.host.sampled_at)}</dd></div>
            </dl>
          {:else}
            <div class="empty compact"><Info size={16} /><div><strong>No host statistics yet</strong><p>Crafty has not recorded a host sample.</p></div></div>
          {/if}
        </section>
      </div>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1180px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .dot-sep { margin: 0 6px; color: var(--faint); }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .metrics { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); margin-bottom: 22px; }
  .metric { display: grid; gap: 3px; padding: 12px 14px 12px 0; margin-right: 14px; border-right: 1px solid var(--border); min-width: 0; }
  .metric:last-child { border-right: none; margin-right: 0; padding-right: 0; }
  .label { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 11px; font-weight: 550; white-space: nowrap; }
  .value { font-size: 18px; line-height: 1.25; font-weight: 610; letter-spacing: -0.025em; white-space: nowrap; }
  .value.muted { color: var(--muted); font-size: 14px; font-weight: 540; }
  .sub { color: var(--faint); font-size: 10.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .section { padding-bottom: 22px; }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; white-space: normal; }
  .range-tabs { display: inline-flex; padding: 2px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); flex: none; }
  .range-tab { height: 23px; padding: 0 8px; border: none; border-radius: 5px; background: transparent; color: var(--muted); font-size: 11px; font-weight: 570; font-variant-numeric: tabular-nums; }
  .range-tab:hover { color: var(--text); }
  .range-tab.active { background: var(--surface-active); color: var(--text); box-shadow: inset 0 0 0 1px var(--border-strong); }
  .chart-box { border: 1px solid var(--border); border-radius: 9px; background: var(--surface); padding: 12px 10px 6px; }
  .chart-note { display: flex; align-items: center; gap: 5px; margin: 7px 0 0; color: var(--faint); font-size: 10.5px; }
  .stale { color: var(--warn); }
  .retained-section { margin-bottom: 4px; }
  .spark-card { margin-bottom: 22px; padding: 13px 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); }
  .spark-pills { display: flex; align-items: center; gap: 6px; flex: none; }
  .spark-layout { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(220px, 0.65fr); gap: 18px; }
  .spark-main { min-width: 0; display: grid; gap: 8px; align-content: start; }
  .spark-reason { display: flex; align-items: flex-start; gap: 5px; margin: 0; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .spark-reason :global(svg) { flex: none; margin-top: 1px; }
  .spark-active { display: grid; gap: 6px; padding: 9px 10px; border: 1px solid color-mix(in srgb, var(--info) 30%, transparent); border-radius: 8px; background: var(--info-soft); color: var(--info); }
  .spark-active-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 11.5px; flex-wrap: wrap; }
  .spark-active-head span { display: inline-flex; align-items: center; gap: 5px; }
  .spark-active small { color: var(--muted); font-size: 10.5px; line-height: 1.4; }
  .spark-bar { height: 5px; border-radius: 999px; background: color-mix(in srgb, var(--info) 18%, transparent); overflow: hidden; }
  .spark-bar span { display: block; height: 100%; border-radius: inherit; background: var(--info); transition: width 0.4s ease; }
  .spark-controls { display: flex; align-items: flex-end; flex-wrap: wrap; gap: 8px; }
  .spark-timeout { display: grid; gap: 4px; font-size: 11px; font-weight: 550; color: var(--muted); }
  .spark-timeout select { height: 32px; min-width: 135px; padding: 0 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); color: var(--text); font-size: 12px; outline: none; }
  .spark-timeout select:focus { border-color: var(--accent); }
  .spark-hint { display: flex; align-items: flex-start; gap: 5px; margin: 0; color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .spark-hint :global(svg) { flex: none; margin-top: 1px; }
  .spark-warning { display: flex; align-items: flex-start; gap: 6px; margin: 2px 0 0; padding: 7px 8px; border: 1px solid color-mix(in srgb, var(--warning) 30%, transparent); border-radius: 6px; background: color-mix(in srgb, var(--warning) 8%, transparent); color: var(--text-soft); font-size: 10.5px; line-height: 1.45; }
  .spark-warning :global(svg) { flex: none; margin-top: 1px; color: var(--warning); }
  .spark-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 11.5px; line-height: 1.4; }
  .spark-side { border-left: 1px solid var(--border); padding-left: 16px; min-width: 0; }
  .spark-side-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; font-size: 12px; }
  .spark-side-head strong { font-size: 11.5px; font-weight: 610; color: var(--text-soft); }
  .spark-empty { margin: 0; color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .spark-reports { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  .spark-reports li { display: grid; gap: 1px; padding: 6px 7px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); }
  .spark-reports a { display: inline-flex; align-items: center; justify-content: space-between; gap: 6px; color: var(--accent-bright); text-decoration: none; font-size: 11.5px; }
  .spark-reports a:hover { text-decoration: underline; text-underline-offset: 2px; }
  .spark-reports small { color: var(--faint); font-size: 10px; }
  .empty.error { border-color: color-mix(in srgb, var(--danger) 35%, transparent); color: var(--danger); }
  .two-col { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 24px; }
  .side { border-left: 1px solid var(--border); padding-left: 22px; }
  .event-list { border: 1px solid var(--border); border-radius: 8px; background: var(--bg-elevated); max-height: 230px; overflow: auto; padding: 5px 0; font-size: 11.5px; line-height: 1.6; }
  .event-row { display: flex; gap: 9px; padding: 2px 10px; color: var(--log-info); white-space: pre; min-width: max-content; }
  .event-tag { width: 38px; flex: none; font-size: 9.5px; font-weight: 650; text-transform: uppercase; letter-spacing: 0.05em; }
  .event-row.warn { color: var(--log-warn); }
  .event-row.error { color: var(--log-error); }
  .host { margin: 0; display: grid; gap: 10px; }
  .host div { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; font-size: 12px; }
  .host dt { color: var(--muted); white-space: nowrap; }
  .host dd { margin: 0; font-weight: 570; text-align: right; }
  .host dd span { color: var(--faint); font-weight: 450; font-size: 11px; }
  .empty { display: flex; align-items: flex-start; gap: 10px; padding: 18px 14px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); }
  .empty.compact { padding: 13px 12px; }
  .empty :global(svg) { flex: none; margin-top: 1px; }
  .empty strong { display: block; color: var(--text-soft); font-size: 12.5px; font-weight: 600; }
  .empty p { margin: 3px 0 0; font-size: 12px; line-height: 1.5; }
  .link-btn { display: inline-flex; align-items: center; gap: 5px; border: none; background: transparent; padding: 0; color: var(--accent-bright); font-size: 12px; font-weight: 550; white-space: nowrap; }
  .link-btn:hover { text-decoration: underline; text-underline-offset: 2px; }
  .state-box { display: flex; align-items: flex-start; gap: 10px; padding: 14px; border: 1px solid color-mix(in srgb, var(--danger) 40%, transparent); border-radius: 8px; background: var(--surface); }
  .state-box p { margin: 3px 0 0; color: var(--muted); font-size: 12px; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  @media (max-width: 1000px) {
    .metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .metric:nth-child(3) { border-right: none; margin-right: 0; }
    .metric:nth-child(-n + 3) { border-bottom: 1px solid var(--border); }
    .two-col { grid-template-columns: 1fr; }
    .side { border-left: none; border-top: 1px solid var(--border); padding-left: 0; padding-top: 18px; }
    .spark-layout { grid-template-columns: 1fr; }
    .spark-side { border-left: none; border-top: 1px solid var(--border); padding-left: 0; padding-top: 12px; }
  }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .metric { border-bottom: 1px solid var(--border); }
    .metric:nth-child(3) { border-right: 1px solid var(--border); margin-right: 14px; }
    .metric:nth-child(2n) { border-right: none; margin-right: 0; }
    .metric:nth-child(n + 5) { border-bottom: none; }
    .section-head { flex-wrap: wrap; }
  }
</style>
