<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    ArrowDownToLine,
    ArrowUpToLine,
    Clock3,
    Cpu,
    Gauge,
    HardDrive,
    Info,
    LoaderCircle,
    MemoryStick,
    Network,
    RefreshCw,
    Server,
    Timer
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { updateQuery } from '../lib/router.svelte';
  import { themeState } from '../lib/theme.svelte';
  import type { HostData, ServerRow } from '../lib/types';
  import { bytes, formatDateTime, relativeTime } from '../lib/format';

  type HostChartMode = 'overview' | 'disk' | 'network';

  type HostHistoryPoint = {
    t?: string | null;
    ts?: number | null;
    cpu?: number | null;
    mem_percent?: number | null;
    disk_free_percent?: number | null;
    disk_free_bytes?: number | null;
    disk_read_bps?: number | null;
    disk_write_bps?: number | null;
    net_sent_bps?: number | null;
    net_recv_bps?: number | null;
    samples?: number | null;
  };

  type HostHistoryData = {
    range: string;
    from?: string | null;
    to?: string | null;
    bucket_seconds: number;
    samples: number;
    points: HostHistoryPoint[];
    oldest_sample?: string | null;
    newest_sample?: string | null;
    last_collected?: string | null;
    stale?: boolean;
    retention_days?: number;
    sample_interval_seconds?: number;
    source?: string;
  };

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  const hostRanges = ['15m', '1h', '6h', '24h', '7d', '30d'];
  const hostModes: { key: HostChartMode; label: string }[] = [
    { key: 'overview', label: 'CPU & memory' },
    { key: 'disk', label: 'Disk I/O' },
    { key: 'network', label: 'Network' }
  ];

  function readInitialQuery(): URLSearchParams {
    try {
      return new URLSearchParams(window.location.search);
    } catch {
      return new URLSearchParams();
    }
  }

  function parseEpochParam(raw: string | null): number | null {
    if (!raw) return null;
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : null;
  }

  function epochToInput(epochSeconds: number): string {
    const d = new Date(epochSeconds * 1000);
    if (Number.isNaN(d.getTime())) return '';
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  const initialQuery = readInitialQuery();
  const initialSpan = initialQuery.get('host_span');
  const initialFrom = parseEpochParam(initialQuery.get('host_from'));
  const initialTo = parseEpochParam(initialQuery.get('host_to'));
  const initialCustom = initialSpan === 'custom' && initialFrom !== null && initialTo !== null && initialFrom < initialTo;

  let data = $state<HostData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let samples = $state<{ t: number; host: number; proc: number }[]>([]);
  let pollTimer: number | null = null;
  let hostHistTimer: number | null = null;
  let reqSeq = 0;

  let HostChart = $state<any>(null);
  let hostRange = $state(initialCustom ? 'custom' : initialSpan && hostRanges.includes(initialSpan) ? initialSpan : '1h');
  let hostFromEpoch = $state<number | null>(initialCustom ? initialFrom : null);
  let hostToEpoch = $state<number | null>(initialCustom ? initialTo : null);
  let hostCustomOpen = $state(false);
  let hostCustomError = $state('');
  let hostCustomFromInput = $state(initialCustom && initialFrom !== null ? epochToInput(initialFrom) : '');
  let hostCustomToInput = $state(initialCustom && initialTo !== null ? epochToInput(initialTo) : '');
  let hostMode = $state<HostChartMode>('overview');
  let hostHist = $state<HostHistoryData | null>(null);
  let hostHistLoading = $state(false);
  let hostHistError = $state('');
  let hostHistSeq = 0;

  const displayName = $derived(data ? server?.name ?? 'Server' : server?.name ?? 'Server');

  async function load(silent = false) {
    const seq = ++reqSeq;
    if (!silent) loading = true;
    try {
      const next = await api<HostData>(`/servers/${serverId}/host`);
      if (seq !== reqSeq) return;
      data = next;
      error = '';
      const hostCpu = Number(next.host.cpu_percent ?? 0);
      const procCpu = Number(next.process.cpu_percent ?? 0);
      samples = [...samples, { t: Date.now(), host: Math.max(0, Math.min(100, hostCpu)), proc: Math.max(0, Math.min(100, procCpu)) }].slice(-40);
    } catch (err) {
      if (seq !== reqSeq) return;
      if (!data) error = err instanceof Error ? err.message : 'Could not load host metrics';
    } finally {
      if (seq === reqSeq) loading = false;
    }
  }

  async function loadHostHistory(silent = false) {
    const seq = ++hostHistSeq;
    if (!silent) hostHistLoading = true;
    try {
      if (hostRange === 'custom' && (hostFromEpoch === null || hostToEpoch === null)) {
        if (seq === hostHistSeq) hostHistError = 'Choose both a start and an end time for the custom range.';
        return;
      }
      let url = `/servers/${serverId}/host/history?range=${encodeURIComponent(hostRange)}`;
      if (hostRange === 'custom') url += `&from=${hostFromEpoch}&to=${hostToEpoch}`;
      const next = await api<HostHistoryData>(url);
      if (seq !== hostHistSeq) return;
      hostHist = next;
      hostHistError = '';
    } catch (err) {
      if (seq !== hostHistSeq) return;
      if (!hostHist) hostHistError = err instanceof Error ? err.message : 'Could not load retained host history';
    } finally {
      if (seq === hostHistSeq) hostHistLoading = false;
    }
  }

  $effect(() => {
    serverId;
    samples = [];
    data = null;
    load();
  });

  $effect(() => {
    serverId;
    hostRange;
    hostFromEpoch;
    hostToEpoch;
    hostHist = null;
    hostHistError = '';
    loadHostHistory();
  });

  function setHostRange(next: string) {
    hostCustomOpen = false;
    hostCustomError = '';
    const same = hostRange === next && hostFromEpoch === null && hostToEpoch === null;
    hostRange = next;
    hostFromEpoch = null;
    hostToEpoch = null;
    updateQuery({ host_span: next, host_from: null, host_to: null }, true);
    if (same) loadHostHistory();
  }

  function toggleHostCustomPanel() {
    hostCustomError = '';
    if (!hostCustomOpen) {
      const now = Math.floor(Date.now() / 1000);
      if (!hostCustomFromInput) hostCustomFromInput = epochToInput(hostFromEpoch ?? now - 3600);
      if (!hostCustomToInput) hostCustomToInput = epochToInput(hostToEpoch ?? now);
    }
    hostCustomOpen = !hostCustomOpen;
  }

  function applyHostCustomRange() {
    hostCustomError = '';
    if (!hostCustomFromInput || !hostCustomToInput) {
      hostCustomError = 'Choose both a start and an end time.';
      return;
    }
    const fromMs = new Date(hostCustomFromInput).getTime();
    const toMs = new Date(hostCustomToInput).getTime();
    if (!Number.isFinite(fromMs) || !Number.isFinite(toMs)) {
      hostCustomError = 'Choose both a start and an end time.';
      return;
    }
    const from = Math.floor(fromMs / 1000);
    const to = Math.floor(toMs / 1000);
    if (from >= to) {
      hostCustomError = 'Start time must be earlier than end time.';
      return;
    }
    const unchanged = hostRange === 'custom' && hostFromEpoch === from && hostToEpoch === to;
    hostCustomOpen = false;
    hostRange = 'custom';
    hostFromEpoch = from;
    hostToEpoch = to;
    updateQuery({ host_span: 'custom', host_from: String(from), host_to: String(to) }, true);
    if (unchanged) loadHostHistory();
  }

  function clearHostCustomRange() {
    hostCustomOpen = false;
    hostCustomError = '';
    const already = hostRange === '1h' && hostFromEpoch === null && hostToEpoch === null;
    hostRange = '1h';
    hostFromEpoch = null;
    hostToEpoch = null;
    updateQuery({ host_span: '1h', host_from: null, host_to: null }, true);
    if (already) loadHostHistory();
  }

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) {
      load(true);
      loadHostHistory(true);
    }
  }

  onMount(() => {
    import('./HostChart.svelte').then((m) => {
      HostChart = m.default;
    });
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, 3000);
    hostHistTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') loadHostHistory(true);
    }, 30000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
      if (hostHistTimer) window.clearInterval(hostHistTimer);
      window.removeEventListener('mallard-server-changed', onServerChanged);
    };
  });

  function fmtUptime(seconds: number | null): string {
    if (seconds === null || seconds === undefined) return '—';
    const d = Math.floor(seconds / 86400);
    const h = Math.floor((seconds % 86400) / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    return d > 0 ? `${d}d ${h}h ${m}m` : `${h}h ${m}m ${s}s`;
  }

  function sparkPath(values: number[], width = 360, height = 72, pad = 4): string {
    if (values.length < 2) return '';
    const max = 100;
    const step = (width - pad * 2) / Math.max(1, values.length - 1);
    return values
      .map((v, i) => {
        const x = pad + i * step;
        const y = pad + (1 - Math.min(max, Math.max(0, v)) / max) * (height - pad * 2);
        return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' ');
  }

  const hostPath = $derived(sparkPath(samples.map((s) => s.host)));
  const procPath = $derived(sparkPath(samples.map((s) => s.proc)));
  const h = $derived(data?.host ?? null);
  const proc = $derived(data?.process ?? null);
  const hostCustomLabel = $derived.by(() => {
    if (hostRange !== 'custom' || hostFromEpoch === null || hostToEpoch === null) return '';
    return `${formatDateTime(new Date(hostFromEpoch * 1000).toISOString())} → ${formatDateTime(new Date(hostToEpoch * 1000).toISOString())}`;
  });
</script>

<svelte:head><title>{displayName} · Host · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Host</h1>
          <span class="pill">{displayName}</span>
          <span class="pill" class:pill-ok={proc?.running} class:pill-warn={proc ? !proc.running : false}>{proc?.running ? 'Java process running' : 'Java process stopped'}</span>
        </div>
        <p class="head-sub">Machine-wide host counters, kept separate from the Minecraft Java process · sampled {data ? relativeTime(data.sampled_at) : '—'}</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh host metrics" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
      </div>
    </header>

    {#if error && !data}
      <div class="state"><AlertTriangle size={20} /><h2>Could not load host metrics</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading host metrics…</div>
    {:else if data && h}
      <section class="metrics" aria-label="Host summary">
        <div class="metric">
          <span class="label"><Cpu size={12} /> Host CPU</span>
          <span class="value tabular">{h.cpu_percent.toFixed(1)}%</span>
          <span class="sub">{h.cpu_cores_physical ?? '—'} physical / {h.cpu_cores_logical ?? '—'} logical cores{h.cpu_freq_mhz ? ` · ${Math.round(h.cpu_freq_mhz)} MHz` : ''}</span>
        </div>
        <div class="metric">
          <span class="label"><MemoryStick size={12} /> Host memory</span>
          <span class="value tabular">{h.mem_percent !== null ? `${Number(h.mem_percent).toFixed(1)}%` : '—'}</span>
          <span class="sub">{bytes(h.mem_used)} used of {bytes(h.mem_total)}{h.swap_percent !== null ? ` · swap ${Number(h.swap_percent).toFixed(1)}%` : ''}</span>
        </div>
        <div class="metric">
          <span class="label"><HardDrive size={12} /> Server drive free</span>
          <span class="value tabular">{bytes(h.disk_free)}</span>
          <span class="sub">{bytes(h.disk_used)} used of {bytes(h.disk_total)} · {h.disk_percent !== null ? `${Number(h.disk_percent).toFixed(1)}%` : '—'} · {h.disk_path ?? 'drive'}</span>
        </div>
        <div class="metric">
          <span class="label"><Timer size={12} /> Host uptime</span>
          <span class="value tabular">{fmtUptime(h.uptime_seconds)}</span>
          <span class="sub">Booted {formatDateTime(h.boot_time)}</span>
        </div>
      </section>

      <div class="grid">
        <section class="section">
          <div class="section-head">
            <div>
              <h2><Gauge size={15} /> Live CPU · host vs Java</h2>
              <p class="sub">Client-side samples every 3 seconds while this page is open · scale 0–100%. Host CPU is machine-wide; process CPU is the Crafty-reported Java figure.</p>
            </div>
          </div>
          <div class="spark-box">
            <div class="legend">
              <span><i class="swatch host"></i> Host CPU {h.cpu_percent.toFixed(1)}%</span>
              <span><i class="swatch proc"></i> Java process {Number(proc?.cpu_percent ?? 0).toFixed(1)}%</span>
              <span class="sample-count">{samples.length} sample{samples.length === 1 ? '' : 's'}</span>
            </div>
            {#if samples.length < 2}
              <div class="spark-empty">Collecting live samples — the next poll in a few seconds draws the line.</div>
            {:else}
              <svg class="spark" viewBox="0 0 360 72" preserveAspectRatio="none" role="img" aria-label="Live host and Java process CPU percentage chart">
                <line x1="4" y1="36" x2="356" y2="36" class="grid-line" />
                <line x1="4" y1="4" x2="356" y2="4" class="grid-line" />
                <line x1="4" y1="68" x2="356" y2="68" class="grid-line" />
                {#if hostPath}<path d={hostPath} class="line host" />{/if}
                {#if procPath}<path d={procPath} class="line proc" />{/if}
              </svg>
            {/if}
            <div class="axis"><span>older</span><span>now</span></div>
          </div>
        </section>

        <section class="section side">
          <div class="section-head">
            <div>
              <h2><Server size={15} /> Java process</h2>
              <p class="sub">Reported by Crafty for this server, not host totals</p>
            </div>
          </div>
          <dl class="facts">
            <div><dt>State</dt><dd class:ok={proc?.running}>{proc?.running ? 'Running' : 'Stopped'}</dd></div>
            <div><dt>PID</dt><dd class="tabular">{proc?.pid ?? '—'}</dd></div>
            <div><dt>Process CPU</dt><dd class="tabular">{Number(proc?.cpu_percent ?? 0).toFixed(1)}%</dd></div>
            <div><dt>Process memory</dt><dd class="tabular">{bytes(proc?.mem_bytes)}</dd></div>
            <div><dt>Share of host RAM</dt><dd class="tabular">{Number(proc?.mem_percent ?? 0).toFixed(1)}%</dd></div>
            <div><dt>World</dt><dd>{proc?.world_name ?? '—'}</dd></div>
          </dl>
        </section>
      </div>

      <section class="section host-history">
        <div class="section-head">
          <div>
            <h2><Clock3 size={15} /> Host history · Mallard store</h2>
            <p class="sub">Retained host CPU, memory, disk free, disk I/O and network rates from Mallard's bounded collector. Missing samples stay as gaps, never zero.</p>
          </div>
          <div class="range-tools">
            <div class="range-tabs" role="tablist" aria-label="Host history range">
              {#each hostRanges as r (r)}
                <button class="range-tab" class:active={hostRange === r} role="tab" aria-selected={hostRange === r} onclick={() => setHostRange(r)}>{r}</button>
              {/each}
            </div>
            <button class="btn small custom-range-toggle" class:active={hostRange === 'custom' || hostCustomOpen} onclick={toggleHostCustomPanel} aria-expanded={hostCustomOpen} title="Choose a custom host history window">
              <Clock3 size={12} /> Custom range
            </button>
          </div>
        </div>
        {#if hostCustomOpen}
          <div class="custom-range-panel">
            <label class="field">
              <span>From</span>
              <input type="datetime-local" bind:value={hostCustomFromInput} disabled={hostHistLoading} />
            </label>
            <label class="field">
              <span>To</span>
              <input type="datetime-local" bind:value={hostCustomToInput} disabled={hostHistLoading} />
            </label>
            <div class="custom-range-actions">
              <button class="btn btn-primary small" onclick={applyHostCustomRange} disabled={hostHistLoading}>Apply</button>
              <button class="btn small" onclick={clearHostCustomRange} disabled={hostHistLoading}>Clear</button>
            </div>
            {#if hostCustomError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{hostCustomError}</span></div>{/if}
          </div>
        {/if}
        <div class="chart-mode-tabs" role="tablist" aria-label="Host history chart mode">
          {#each hostModes as m (m.key)}
            <button class="chart-mode-tab" class:active={hostMode === m.key} role="tab" aria-selected={hostMode === m.key} onclick={() => (hostMode = m.key)}>{m.label}</button>
          {/each}
        </div>
        {#if hostHistError && !hostHist}
          <div class="empty compact error"><AlertTriangle size={16} /><div><strong>Could not load retained host history</strong><p>{hostHistError}</p></div></div>
        {:else if hostHistLoading && !hostHist}
          <div class="loading"><LoaderCircle size={16} class="spin" /> Loading retained host samples…</div>
        {:else if hostHist}
          {#if hostHist.points.length === 0}
            <div class="empty">
              <Clock3 size={18} />
              <div>
                <strong>No retained host samples in this range yet</strong>
                <p>Mallard's background collector records a host sample every {hostHist.sample_interval_seconds ?? 30}s and keeps {hostHist.retention_days ?? 30} days. New samples appear here automatically.</p>
              </div>
            </div>
          {:else if HostChart}
            <div class="chart-box">
              <HostChart points={hostHist.points} theme={themeState.theme} range={hostRange} mode={hostMode} />
            </div>
          {:else}
            <div class="empty"><LoaderCircle size={17} class="spin" /><div><strong>Loading chart modules…</strong><p>The retained host samples are ready; chart modules load on demand.</p></div></div>
          {/if}
          {#if hostHist.points.length > 0}
            <p class="chart-note">
              <Clock3 size={12} /> {hostHist.points.length} buckets from {hostHist.samples} samples · {hostRange === 'custom' ? `custom (${hostCustomLabel})` : hostRange} · bucket {hostHist.bucket_seconds}s · source: Mallard retention store
              {#if hostHist.last_collected}<span>· last collected {relativeTime(hostHist.last_collected)}</span>{/if}
              {#if hostHist.stale}<span class="stale">· retained host history is stale</span>{/if}
            </p>
            {#if hostHist.oldest_sample || hostHist.newest_sample}
              <p class="chart-note"><Info size={12} /> Samples {hostHist.oldest_sample ? formatDateTime(hostHist.oldest_sample) : '—'} → {hostHist.newest_sample ? formatDateTime(hostHist.newest_sample) : '—'} · missing samples remain gaps</p>
            {/if}
          {/if}
        {/if}
      </section>

      <div class="grid lower">
        <section class="section">
          <div class="section-head">
            <div>
              <h2><ArrowDownToLine size={15} /> Disk I/O</h2>
              <p class="sub">Cumulative host counters since boot (all drives)</p>
            </div>
          </div>
          <dl class="facts">
            <div><dt><ArrowDownToLine size={12} /> Read</dt><dd class="tabular">{bytes(h.disk_read_bytes)} <span>{h.disk_read_count !== null ? `${Number(h.disk_read_count).toLocaleString('en-GB')} ops` : ''}</span></dd></div>
            <div><dt><ArrowUpToLine size={12} /> Written</dt><dd class="tabular">{bytes(h.disk_write_bytes)} <span>{h.disk_write_count !== null ? `${Number(h.disk_write_count).toLocaleString('en-GB')} ops` : ''}</span></dd></div>
            {#if h.load_avg}<div><dt><Gauge size={12} /> Load average</dt><dd class="tabular">{h.load_avg.map((v) => v.toFixed(2)).join(' · ')}</dd></div>{/if}
          </dl>
        </section>
        <section class="section">
          <div class="section-head">
            <div>
              <h2><Network size={15} /> Network I/O</h2>
              <p class="sub">Cumulative host counters since boot (all interfaces)</p>
            </div>
          </div>
          <dl class="facts">
            <div><dt><ArrowDownToLine size={12} /> Received</dt><dd class="tabular">{bytes(h.net_bytes_recv)} <span>{h.net_packets_recv !== null ? `${Number(h.net_packets_recv).toLocaleString('en-GB')} packets` : ''}</span></dd></div>
            <div><dt><ArrowUpToLine size={12} /> Sent</dt><dd class="tabular">{bytes(h.net_bytes_sent)} <span>{h.net_packets_sent !== null ? `${Number(h.net_packets_sent).toLocaleString('en-GB')} packets` : ''}</span></dd></div>
          </dl>
        </section>
        <section class="section">
          <div class="section-head">
            <div>
              <h2><Clock3 size={15} /> Crafty host sample</h2>
              <p class="sub">Last value recorded by the Crafty host collector</p>
            </div>
          </div>
          {#if data.crafty}
            <dl class="facts">
              <div><dt>Crafty CPU</dt><dd class="tabular">{data.crafty.cpu_usage !== null ? `${data.crafty.cpu_usage}%` : '—'} <span>{data.crafty.cpu_cores ?? '—'} cores</span></dd></div>
              <div><dt>Crafty memory</dt><dd class="tabular">{data.crafty.mem_percent !== null ? `${data.crafty.mem_percent}%` : '—'} <span>{data.crafty.mem_usage ?? '—'} / {data.crafty.mem_total ?? '—'}</span></dd></div>
              <div><dt>Recorded at</dt><dd class="tabular">{formatDateTime(data.crafty.sampled_at)}</dd></div>
            </dl>
          {:else}
            <div class="empty"><p>Crafty has not recorded a host sample yet.</p></div>
          {/if}
        </section>
      </div>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1120px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); margin-bottom: 22px; }
  .metric { display: grid; gap: 3px; padding: 12px 14px 12px 0; margin-right: 14px; border-right: 1px solid var(--border); min-width: 0; }
  .metric:last-child { border-right: none; margin-right: 0; padding-right: 0; }
  .label { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 11px; font-weight: 550; white-space: nowrap; }
  .value { font-size: 19px; line-height: 1.25; font-weight: 610; letter-spacing: -0.025em; white-space: nowrap; }
  .sub { color: var(--faint); font-size: 10.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .grid { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 24px; }
  .grid.lower { grid-template-columns: repeat(3, minmax(0, 1fr)); margin-top: 4px; border-top: 1px solid var(--border); padding-top: 18px; }
  .section { padding-bottom: 22px; min-width: 0; }
  .side { border-left: 1px solid var(--border); padding-left: 22px; }
  .section-head { margin-bottom: 10px; display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; white-space: normal; }
  .host-history { margin-top: 2px; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .range-tools { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: 6px; flex: none; }
  .range-tabs { display: inline-flex; padding: 2px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); flex: none; }
  .range-tab { height: 23px; padding: 0 8px; border: none; border-radius: 5px; background: transparent; color: var(--muted); font-size: 11px; font-weight: 570; font-variant-numeric: tabular-nums; }
  .range-tab:hover { color: var(--text); }
  .range-tab.active { background: var(--surface-active); color: var(--text); box-shadow: inset 0 0 0 1px var(--border-strong); }
  .custom-range-toggle.active { border-color: var(--accent-border); color: var(--accent-bright); background: var(--accent-soft); }
  .custom-range-panel { display: flex; align-items: flex-end; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; padding: 9px 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
  .custom-range-panel .field { display: grid; gap: 4px; font-size: 11px; font-weight: 560; color: var(--muted); }
  .custom-range-panel input { height: 30px; padding: 0 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); color: var(--text); font-size: 11.5px; outline: none; color-scheme: dark; }
  .custom-range-panel input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .custom-range-actions { display: flex; gap: 6px; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 11.5px; line-height: 1.4; }
  .custom-range-panel .form-error { flex-basis: 100%; margin: 0; }
  .chart-mode-tabs { display: inline-flex; flex-wrap: wrap; gap: 2px; margin-bottom: 8px; padding: 2px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); }
  .chart-mode-tab { height: 25px; padding: 0 9px; border: none; border-radius: 5px; background: transparent; color: var(--muted); font-size: 11px; font-weight: 570; }
  .chart-mode-tab:hover { color: var(--text); }
  .chart-mode-tab.active { background: var(--surface-active); color: var(--text); box-shadow: inset 0 0 0 1px var(--border-strong); }
  .chart-box { border: 1px solid var(--border); border-radius: 9px; background: var(--surface); padding: 12px 10px 6px; min-width: 0; }
  .chart-note { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; margin: 7px 0 0; color: var(--faint); font-size: 10.5px; }
  .stale { color: var(--warn); }
  .spark-box { border: 1px solid var(--border); border-radius: 9px; background: var(--surface); padding: 10px 12px 8px; }
  .legend { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; font-size: 11px; color: var(--muted); margin-bottom: 6px; }
  .legend span { display: inline-flex; align-items: center; gap: 5px; font-variant-numeric: tabular-nums; }
  .swatch { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .swatch.host { background: var(--accent-bright); }
  .swatch.proc { background: var(--info); }
  .sample-count { margin-left: auto; color: var(--faint); }
  .spark { width: 100%; height: 128px; display: block; overflow: visible; }
  .grid-line { stroke: var(--border); stroke-width: 1; stroke-dasharray: 3 4; }
  .line { fill: none; stroke-width: 1.8; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
  .line.host { stroke: var(--accent-bright); }
  .line.proc { stroke: var(--info); stroke-width: 1.5; }
  .spark-empty { height: 128px; display: grid; place-items: center; color: var(--muted); font-size: 12px; text-align: center; padding: 0 16px; }
  .axis { display: flex; justify-content: space-between; margin-top: 2px; color: var(--faint); font-size: 10px; }
  .facts { margin: 0; display: grid; gap: 9px; }
  .facts div { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; font-size: 12px; }
  .facts dt { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); white-space: nowrap; }
  .facts dd { margin: 0; font-weight: 570; text-align: right; color: var(--text-soft); }
  .facts dd.ok { color: var(--accent-bright); }
  .facts dd span { color: var(--faint); font-weight: 450; font-size: 11px; }
  .empty { display: flex; align-items: flex-start; gap: 9px; padding: 13px 12px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); font-size: 12px; line-height: 1.5; }
  .empty.compact { padding: 10px 11px; }
  .empty.error { border-color: color-mix(in srgb, var(--danger) 35%, transparent); color: var(--danger); }
  .empty :global(svg) { flex: none; margin-top: 1px; }
  .empty strong { display: block; color: var(--text-soft); font-size: 12.5px; font-weight: 600; }
  .empty p { margin: 2px 0 0; color: var(--muted); font-size: 12px; }
  .state { margin: 44px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  @media (max-width: 980px) {
    .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .metric { border-bottom: 1px solid var(--border); }
    .metric:nth-child(2n) { border-right: none; margin-right: 0; }
    .metric:nth-child(n + 3) { border-bottom: none; }
    .grid { grid-template-columns: 1fr; }
    .side { border-left: none; border-top: 1px solid var(--border); padding-left: 0; padding-top: 18px; }
    .grid.lower { grid-template-columns: 1fr; gap: 0; }
  }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .section-head { flex-wrap: wrap; }
    .range-tools { justify-content: flex-start; }
    .custom-range-panel { align-items: stretch; flex-direction: column; }
    .custom-range-panel .field { width: 100%; }
    .custom-range-panel input { width: 100%; box-sizing: border-box; }
    .custom-range-actions .btn { flex: 1; justify-content: center; }
  }
</style>
