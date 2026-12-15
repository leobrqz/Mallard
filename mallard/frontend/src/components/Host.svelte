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
    LoaderCircle,
    MemoryStick,
    Network,
    RefreshCw,
    Server,
    Timer
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import type { HostData, ServerRow } from '../lib/types';
  import { bytes, formatDateTime, relativeTime } from '../lib/format';

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let data = $state<HostData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let samples = $state<{ t: number; host: number; proc: number }[]>([]);
  let pollTimer: number | null = null;
  let reqSeq = 0;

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
      loading = false;
    }
  }

  $effect(() => {
    serverId;
    samples = [];
    data = null;
    load();
  });

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) load(true);
  }

  onMount(() => {
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, 3000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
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
              <p class="sub">Last value recorded by the preserved Crafty collector</p>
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
  .section-head { margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; white-space: normal; }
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
  .empty p { margin: 0; color: var(--muted); font-size: 12px; }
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
  }
</style>
