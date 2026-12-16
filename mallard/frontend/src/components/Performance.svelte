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
    LockKeyhole,
    MemoryStick,
    Play,
    RefreshCw,
    TerminalSquare,
    Users,
    X,
    Zap
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { navigate, updateQuery } from '../lib/router.svelte';
  import { themeState } from '../lib/theme.svelte';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { HistoryPoint, OverviewData, ServerRow, SparkData, TelemetryData, TelemetryInfo } from '../lib/types';
  import { bytes, formatDateTime, formatTime, parseLogLevel, relativeTime } from '../lib/format';

  type ChartMode = 'process' | 'paper' | 'world' | 'jvm';

  type PerfHistoryPoint = HistoryPoint & {
    ts?: number | null;
    max?: number | null;
    samples?: number | null;
    tps?: number | null;
    tps_5m?: number | null;
    tps_15m?: number | null;
    mspt?: number | null;
    entities?: number | null;
    chunks?: number | null;
    jvm_used_mb?: number | null;
    jvm_max_mb?: number | null;
    gc_runs?: number | null;
    gc_time_ms?: number | null;
  };

  type PerfAlertEvent = {
    id?: number | string;
    time?: string | null;
    ts?: number | null;
    server_id?: string | null;
    rule_id?: string;
    kind?: string;
    severity?: string;
    message?: string;
    value?: number | null;
  };

  type PerfHistoryData = {
    range: string;
    from?: string | null;
    to?: string | null;
    bucket_seconds: number;
    samples: number;
    points: PerfHistoryPoint[];
    events?: PerfAlertEvent[];
    oldest_sample?: string | null;
    newest_sample?: string | null;
    retention_days?: number;
    sample_interval_seconds?: number;
    last_collected?: string | null;
    stale?: boolean;
    series_sources?: Record<string, string | null>;
    from_ts?: number | null;
    to_ts?: number | null;
    source?: string;
  };

  type PerfStats = OverviewData['stats'] & {
    live_pending?: boolean;
    source?: 'live' | 'database' | null;
  };

  type PerfOverviewData = Omit<OverviewData, 'stats'> & { stats: PerfStats };

  type CorrelationSample = Omit<PerfHistoryPoint, 'online'> & {
    online?: number | null;
    age_seconds?: number | null;
  };

  type CorrelationActiveAlert = {
    key?: string;
    rule_id?: string;
    label?: string;
    severity?: string;
    since?: string | null;
    value?: number | null;
    message?: string;
  };

  type CorrelationConsoleLine = {
    time?: string | null;
    ts?: number | null;
    level?: string;
    text: string;
  };

  type CorrelationData = {
    ts: number;
    window_seconds: number;
    from?: string | null;
    to?: string | null;
    from_ts?: number | null;
    to_ts?: number | null;
    sample: CorrelationSample | null;
    before?: CorrelationSample | null;
    after?: CorrelationSample | null;
    alerts?: { active?: CorrelationActiveAlert[]; events?: PerfAlertEvent[] };
    events?: PerfAlertEvent[];
    console_lines?: CorrelationConsoleLine[];
    logs_allowed?: boolean;
    source?: string;
  };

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

  const histRanges = ['15m', '1h', '6h', '24h', '7d', '30d'];
  const chartModes: { key: ChartMode; label: string }[] = [
    { key: 'process', label: 'Process' },
    { key: 'paper', label: 'Paper ticks' },
    { key: 'world', label: 'World' },
    { key: 'jvm', label: 'JVM' }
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
  const initialSpan = initialQuery.get('hspan');
  const initialFrom = parseEpochParam(initialQuery.get('hfrom'));
  const initialTo = parseEpochParam(initialQuery.get('hto'));
  const initialCustom = initialSpan === 'custom' && initialFrom !== null && initialTo !== null && initialFrom < initialTo;
  const initialSpike = parseEpochParam(initialQuery.get('spike'));

  let PerformanceChart = $state<any>(null);
  let data = $state<PerfOverviewData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let pollTimer: number | null = null;
  let livePendingTimer: number | null = null;
  let liveRetryCount = 0;
  let reqSeq = 0;
  let spark = $state<SparkData | null>(null);
  let sparkLoading = $state(false);
  let sparkError = $state('');
  let sparkBusy = $state(false);
  let sparkTimeout = $state(30);
  let sparkCheckTimer: number | null = null;
  let sparkWatchUntil = 0;
  let hist = $state<PerfHistoryData | null>(null);
  let histRange = $state(initialCustom ? 'custom' : initialSpan && histRanges.includes(initialSpan) ? initialSpan : '1h');
  let histFromEpoch = $state<number | null>(initialCustom ? initialFrom : null);
  let histToEpoch = $state<number | null>(initialCustom ? initialTo : null);
  let histLoading = $state(false);
  let histError = $state('');
  let histSeq = 0;
  let customOpen = $state(false);
  let customError = $state('');
  let customFromInput = $state(initialCustom && initialFrom !== null ? epochToInput(initialFrom) : '');
  let customToInput = $state(initialCustom && initialTo !== null ? epochToInput(initialTo) : '');
  let chartMode = $state<ChartMode>('process');
  let telemetry = $state<TelemetryInfo | null>(null);
  let telemetryError = $state('');
  let telemetryTimer: number | null = null;
  let selectedSpike = $state<number | null>(initialSpike);
  let correlation = $state<CorrelationData | null>(null);
  let correlationLoading = $state(false);
  let correlationError = $state('');
  let corrSeq = 0;
  let corrServerTracked = '';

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
      const next = await api<PerfOverviewData>(`/servers/${serverId}/overview?range=${range}`);
      if (seq !== reqSeq) return;
      data = next;
      error = '';
      if (next.stats?.live_pending) {
        if (liveRetryCount < 3) {
          liveRetryCount += 1;
          if (livePendingTimer === null) {
            livePendingTimer = window.setTimeout(() => {
              livePendingTimer = null;
              load(true);
            }, 700);
          }
        }
      } else {
        liveRetryCount = 0;
      }
    } catch (err) {
      if (!data) error = err instanceof Error ? err.message : 'Could not load performance data';
    } finally {
      if (seq === reqSeq) loading = false;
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
    if (livePendingTimer !== null) {
      window.clearTimeout(livePendingTimer);
      livePendingTimer = null;
    }
    liveRetryCount = 0;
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
    const seq = ++histSeq;
    if (!silent) histLoading = true;
    try {
      if (histRange === 'custom' && (histFromEpoch === null || histToEpoch === null)) {
        if (seq === histSeq) histError = 'Choose both a start and an end time for the custom range.';
        return;
      }
      let url = `/servers/${serverId}/history?range=${encodeURIComponent(histRange)}`;
      if (histRange === 'custom') url += `&from=${histFromEpoch}&to=${histToEpoch}`;
      const next = await api<PerfHistoryData>(url);
      if (seq !== histSeq) return;
      hist = next;
      histError = '';
    } catch (err) {
      if (seq !== histSeq) return;
      if (!hist) histError = err instanceof Error ? err.message : 'Could not load retained history';
    } finally {
      if (seq === histSeq) histLoading = false;
    }
  }

  $effect(() => {
    serverId;
    histRange;
    histFromEpoch;
    histToEpoch;
    hist = null;
    histError = '';
    loadHist();
  });

  async function loadTelemetry(silent = false) {
    try {
      const res = await api<TelemetryData>(`/servers/${serverId}/telemetry`);
      telemetry = res.telemetry;
      telemetryError = '';
    } catch (err) {
      if (!silent) telemetryError = err instanceof Error ? err.message : 'Could not load telemetry';
    }
  }

  $effect(() => {
    serverId;
    telemetry = null;
    telemetryError = '';
    loadTelemetry();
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

  function setHistRange(next: string) {
    customOpen = false;
    customError = '';
    const same = histRange === next && histFromEpoch === null && histToEpoch === null;
    histRange = next;
    histFromEpoch = null;
    histToEpoch = null;
    updateQuery({ hspan: next, hfrom: null, hto: null }, true);
    if (same) loadHist();
  }

  function toggleCustomPanel() {
    customError = '';
    if (!customOpen) {
      const now = Math.floor(Date.now() / 1000);
      if (!customFromInput) customFromInput = epochToInput(histFromEpoch ?? now - 3600);
      if (!customToInput) customToInput = epochToInput(histToEpoch ?? now);
    }
    customOpen = !customOpen;
  }

  function applyCustomRange() {
    customError = '';
    if (!customFromInput || !customToInput) {
      customError = 'Choose both a start and an end time.';
      return;
    }
    const fromMs = new Date(customFromInput).getTime();
    const toMs = new Date(customToInput).getTime();
    if (!Number.isFinite(fromMs) || !Number.isFinite(toMs)) {
      customError = 'Choose both a start and an end time.';
      return;
    }
    const from = Math.floor(fromMs / 1000);
    const to = Math.floor(toMs / 1000);
    if (from >= to) {
      customError = 'Start time must be earlier than end time.';
      return;
    }
    const unchanged = histRange === 'custom' && histFromEpoch === from && histToEpoch === to;
    customOpen = false;
    histRange = 'custom';
    histFromEpoch = from;
    histToEpoch = to;
    updateQuery({ hspan: 'custom', hfrom: String(from), hto: String(to) }, true);
    if (unchanged) loadHist();
  }

  function clearCustomRange() {
    customOpen = false;
    customError = '';
    const already = histRange === '1h' && histFromEpoch === null && histToEpoch === null;
    histRange = '1h';
    histFromEpoch = null;
    histToEpoch = null;
    updateQuery({ hspan: '1h', hfrom: null, hto: null }, true);
    if (already) loadHist();
  }

  function eventTs(ev: PerfAlertEvent): number | null {
    if (ev.ts !== null && ev.ts !== undefined) {
      const n = Number(ev.ts);
      if (Number.isFinite(n)) return n;
    }
    if (ev.time) {
      const parsed = Date.parse(ev.time);
      if (Number.isFinite(parsed)) return parsed / 1000;
    }
    return null;
  }

  function eventTimeLabel(ev: PerfAlertEvent): string {
    if (ev.time) return formatDateTime(ev.time);
    const ts = eventTs(ev);
    if (ts !== null) return formatDateTime(new Date(ts * 1000).toISOString());
    return 'Time unknown';
  }

  function consoleTime(line: CorrelationConsoleLine): string {
    if (line.time) return formatTime(line.time);
    if (line.ts !== null && line.ts !== undefined) {
      const n = Number(line.ts);
      if (Number.isFinite(n)) return formatTime(new Date(n * 1000).toISOString());
    }
    return '--:--:--';
  }

  function hasAny(...values: unknown[]): boolean {
    return values.some((v) => v !== null && v !== undefined && Number.isFinite(Number(v)));
  }

  function fmtNum(value: number | null | undefined, digits = 1, suffix = ''): string {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return 'Not reported';
    return `${Number(value).toFixed(digits)}${suffix}`;
  }

  function fmtMaybe(value: number | null | undefined, digits = 1, suffix = ''): string {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
    return `${Number(value).toFixed(digits)}${suffix}`;
  }

  function sampleTimeLabel(sample: CorrelationSample | null): string {
    if (!sample) return 'No retained sample at this time';
    let base = 'Time not recorded';
    if (sample.ts !== null && sample.ts !== undefined && Number.isFinite(Number(sample.ts))) {
      base = formatDateTime(new Date(Number(sample.ts) * 1000).toISOString());
    } else if (sample.t) {
      base = formatDateTime(sample.t);
    }
    if (sample.age_seconds !== null && sample.age_seconds !== undefined && Number.isFinite(Number(sample.age_seconds))) {
      return `${base} · ${Math.abs(Math.round(Number(sample.age_seconds)))}s from spike`;
    }
    return base;
  }

  function handlePointClick(payload: { ts: number; t?: string | null }) {
    if (!Number.isFinite(payload.ts)) return;
    const sec = Math.max(0, Math.floor(payload.ts));
    selectSpike(sec);
  }

  function selectSpike(ts: number) {
    const sec = Math.max(0, Math.floor(ts));
    selectedSpike = sec;
    updateQuery({ spike: String(sec) }, true);
    loadCorrelation(sec);
  }

  async function loadCorrelation(ts: number) {
    const seq = ++corrSeq;
    correlation = null;
    correlationError = '';
    correlationLoading = true;
    try {
      const res = await api<CorrelationData>(`/servers/${serverId}/correlation?ts=${Math.floor(ts)}&window=60`);
      if (seq !== corrSeq) return;
      correlation = res;
    } catch (err) {
      if (seq !== corrSeq) return;
      correlationError = err instanceof Error ? err.message : 'Could not load event correlation';
    } finally {
      if (seq === corrSeq) correlationLoading = false;
    }
  }

  function clearSpike() {
    corrSeq++;
    selectedSpike = null;
    correlation = null;
    correlationError = '';
    correlationLoading = false;
    updateQuery({ spike: null }, true);
  }

  $effect(() => {
    const id = serverId;
    if (corrServerTracked === '') {
      corrServerTracked = id;
      return;
    }
    if (id === corrServerTracked) return;
    corrServerTracked = id;
    corrSeq++;
    selectedSpike = null;
    correlation = null;
    correlationError = '';
    correlationLoading = false;
    updateQuery({ spike: null }, true);
  });

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) setTimeout(() => load(true), 900);
  }

  onMount(() => {
    import('./PerformanceChart.svelte').then((m) => {
      PerformanceChart = m.default;
    });
    if (selectedSpike !== null) loadCorrelation(selectedSpike);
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
    telemetryTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') loadTelemetry(true);
    }, 5000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
      if (sparkCheckTimer) window.clearInterval(sparkCheckTimer);
      if (telemetryTimer) window.clearInterval(telemetryTimer);
      if (livePendingTimer !== null) {
        window.clearTimeout(livePendingTimer);
        livePendingTimer = null;
      }
      window.removeEventListener('mallard-server-changed', onServerChanged);
    };
  });

  const stats = $derived(data?.stats ?? null);
  const running = $derived(Boolean(stats?.running));
  const points = $derived(data?.history.points ?? []);
  const telemetryAvailable = $derived(Boolean(telemetry?.available));
  const telemetryTps = $derived(telemetry?.tps ?? []);
  const telemetryTotalEntities = $derived((telemetry?.worlds ?? []).reduce((sum, w) => sum + Number(w.entities || 0), 0));
  const telemetryTotalChunks = $derived((telemetry?.worlds ?? []).reduce((sum, w) => sum + Number(w.loaded_chunks || 0), 0));
  const telemetryGcRuns = $derived((telemetry?.jvm?.garbage_collectors ?? []).reduce((sum, g) => sum + Math.max(0, Number(g.count || 0)), 0));
  const telemetryGcMs = $derived((telemetry?.jvm?.garbage_collectors ?? []).reduce((sum, g) => sum + Math.max(0, Number(g.time_ms || 0)), 0));
  const name = $derived(data?.server.name ?? server?.name ?? 'Server');
  const sourceLabel = $derived(
    stats?.live_pending
      ? 'refreshing live sample…'
      : stats?.source === 'live'
        ? 'live cache'
        : stats?.source === 'database'
          ? 'last Crafty sample'
          : ''
  );
  const warningLines = $derived.by(() => {
    const lines = data?.recent_logs ?? [];
    return lines
      .map((text) => ({ text, level: parseLogLevel(text) }))
      .filter((l) => l.level === 'warn' || l.level === 'error')
      .slice(-12);
  });
  const histEvents = $derived.by(() => {
    const list = [...(hist?.events ?? [])];
    return list.sort((a, b) => (eventTs(a) ?? 0) - (eventTs(b) ?? 0));
  });
  const customRangeText = $derived.by(() => {
    if (histRange !== 'custom' || histFromEpoch === null || histToEpoch === null) return '';
    return `${formatDateTime(new Date(histFromEpoch * 1000).toISOString())} → ${formatDateTime(new Date(histToEpoch * 1000).toISOString())}`;
  });
  const seriesSourceNote = $derived.by(() => {
    const s = hist?.series_sources;
    if (!s) return '';
    const paper = s.tick ? 'Mallard Bridge retention' : 'not reported';
    const world = s.world ? 'Mallard Bridge retention' : 'not reported';
    const jvm = s.jvm ? 'Mallard Bridge retention' : 'not reported';
    return `Paper series source: ${paper}; process series: Crafty server statistics · world: ${world} · JVM: ${jvm}`;
  });
  const corrSample = $derived<CorrelationSample | null>(correlation?.sample ?? null);
  const corrActive = $derived(correlation?.alerts?.active ?? []);
  const corrConsole = $derived(correlation?.console_lines ?? []);
  const corrEvents = $derived.by(() => {
    const c = correlation;
    if (!c) return [] as PerfAlertEvent[];
    const map = new Map<string, PerfAlertEvent>();
    for (const ev of [...(c.alerts?.events ?? []), ...(c.events ?? [])]) {
      const key = `${ev.id ?? ''}:${ev.rule_id ?? ''}:${ev.ts ?? ev.time ?? ''}:${ev.kind ?? ''}:${ev.message ?? ''}`;
      if (!map.has(key)) map.set(key, ev);
    }
    return [...map.values()].sort((a, b) => (eventTs(a) ?? 0) - (eventTs(b) ?? 0));
  });
  const corrSpikeTime = $derived.by(() => {
    const ts = correlation?.ts ?? selectedSpike;
    if (ts === null || ts === undefined || !Number.isFinite(Number(ts))) return '';
    return formatDateTime(new Date(Number(ts) * 1000).toISOString());
  });
  const correlationSparkDisabled = $derived(
    Boolean(sparkBusy || !spark || spark.running || !spark.available || !spark.server_running || !spark.permissions.commands)
  );
  const correlationSparkHint = $derived.by(() => {
    if (!spark) return 'Checking spark status…';
    if (!spark.permissions.commands) return 'Starting a spark profile requires the Commands permission.';
    if (!spark.server_running) return 'The server must be online to start a spark profile.';
    if (spark.running) return 'A spark profiler session is already running.';
    if (!spark.available) return spark.reason || 'spark is unavailable on this server.';
    if (sparkBusy) return 'Starting spark…';
    return '';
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
          {#if sourceLabel}<span class="dot-sep">·</span> {sourceLabel}{/if}
          {#if stats?.stale}<span class="dot-sep stale">· telemetry stale</span>{/if}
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
          {#if telemetryAvailable && telemetryTps.length > 0}
            <span class="value tabular ok">{telemetryTps[0].toFixed(2)} <span class="metric-dim">TPS</span></span>
            <span class="sub">{telemetry?.mspt !== null && telemetry?.mspt !== undefined ? `${telemetry.mspt.toFixed(1)} mspt · ` : ''}Mallard Bridge telemetry</span>
          {:else}
            <span class="value muted">Not reported</span>
            <span class="sub">Requires Paper telemetry</span>
          {/if}
        </div>
        <div class="metric">
          <span class="label"><Activity size={12} /> GC · entities · chunks</span>
          {#if telemetryAvailable}
            <span class="value tabular">{telemetryTotalEntities} <span class="metric-dim">entities</span></span>
            <span class="sub">{telemetryTotalChunks} loaded chunks · GC {telemetryGcRuns} runs / {telemetryGcMs} ms</span>
          {:else}
            <span class="value muted">Not collected</span>
            <span class="sub">No Paper telemetry</span>
          {/if}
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
            <PerformanceChart {points} theme={themeState.theme} {range} onPointClick={handlePointClick} />
          </div>
          <p class="chart-note">
            <Clock3 size={12} /> {points.length} samples · {ranges.find((r) => r.key === range)?.label ?? range} · source: Crafty server statistics
            {#if stats?.stale}<span class="stale">· latest sample is stale</span>{/if}
          </p>
        {:else}
          <div class="empty"><LoaderCircle size={17} class="spin" /><div><strong>Loading chart modules…</strong><p>The performance data is ready; chart modules load on demand.</p></div></div>
        {/if}
      </section>

      <section class="telemetry-card">
        <div class="section-head">
          <div>
            <h2><Gauge size={15} /> Paper telemetry · live diagnostics</h2>
            <p class="sub">TPS, MSPT, JVM heap/GC, per-player ping and per-world entities/loaded chunks come from the optional Mallard Bridge plugin on Paper; without the bridge these remain honestly unavailable.</p>
          </div>
          <span class="pill" class:pill-ok={telemetryAvailable} class:pill-warn={!telemetryAvailable && telemetry !== null}>{telemetry === null ? 'Checking…' : telemetryAvailable ? 'Bridge live' : 'Not available'}</span>
        </div>
        {#if telemetryError && !telemetry}
          <div class="empty compact error"><AlertTriangle size={16} /><div><strong>Could not load telemetry</strong><p>{telemetryError}</p></div></div>
        {:else if telemetry === null}
          <div class="loading"><LoaderCircle size={16} class="spin" /> Checking Paper telemetry…</div>
        {:else if !telemetryAvailable}
          <div class="empty compact">
            <Info size={16} />
            <div>
              <strong>Paper telemetry bridge not active</strong>
              <p>{telemetry.reason || 'Mallard Bridge telemetry is unavailable.'} Install the optional Mallard Bridge plugin on Paper and configure the loopback URL/token in the backend environment to collect TPS/MSPT, JVM/GC, player ping and world entity/chunk counts. No values are fabricated.</p>
            </div>
          </div>
        {:else}
          <div class="telemetry-grid">
            <div class="tel-stat">
              <span>TPS (1m / 5m / 15m)</span>
              <strong class="tabular">{telemetryTps.length ? telemetryTps.map((v) => v.toFixed(2)).join(' / ') : '—'}</strong>
            </div>
            <div class="tel-stat">
              <span>MSPT (average tick)</span>
              <strong class="tabular">{telemetry.mspt !== null && telemetry.mspt !== undefined ? `${telemetry.mspt.toFixed(2)} ms` : '—'}</strong>
            </div>
            <div class="tel-stat">
              <span>JVM heap used / max</span>
              <strong class="tabular">{bytes(telemetry.jvm?.used_bytes ?? 0)} / {bytes(telemetry.jvm?.max_bytes ?? 0)}</strong>
            </div>
            <div class="tel-stat">
              <span>JVM uptime</span>
              <strong class="tabular">{telemetry.jvm ? `${Math.floor(telemetry.jvm.uptime_ms / 60000)}m ${Math.floor((telemetry.jvm.uptime_ms % 60000) / 1000)}s` : '—'}</strong>
            </div>
            <div class="tel-stat">
              <span>Garbage collection</span>
              <strong class="tabular">{telemetryGcRuns} runs · {telemetryGcMs} ms</strong>
            </div>
            <div class="tel-stat">
              <span>Entities / loaded chunks</span>
              <strong class="tabular">{telemetryTotalEntities} / {telemetryTotalChunks}</strong>
            </div>
          </div>
          <div class="telemetry-detail-grid">
            <div>
              <h3>Garbage collectors</h3>
              {#if (telemetry.jvm?.garbage_collectors ?? []).length === 0}
                <p class="spark-empty">No GC MXBeans reported.</p>
              {:else}
                <div class="tel-table-wrap">
                  <table class="tel-table">
                    <thead><tr><th>Collector</th><th>Runs</th><th>Time</th></tr></thead>
                    <tbody>
                      {#each telemetry.jvm?.garbage_collectors ?? [] as gc (gc.name)}
                        <tr><td>{gc.name}</td><td class="tabular">{gc.count >= 0 ? gc.count : 'n/a'}</td><td class="tabular">{gc.time_ms >= 0 ? `${gc.time_ms} ms` : 'n/a'}</td></tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              {/if}
            </div>
            <div>
              <h3>Per-world statistics</h3>
              {#if (telemetry.worlds ?? []).length === 0}
                <p class="spark-empty">No loaded worlds reported.</p>
              {:else}
                <div class="tel-table-wrap">
                  <table class="tel-table">
                    <thead><tr><th>World</th><th>Players</th><th>Entities</th><th>Chunks</th></tr></thead>
                    <tbody>
                      {#each telemetry.worlds ?? [] as world (world.name)}
                        <tr><td>{world.name}</td><td class="tabular">{world.players}</td><td class="tabular">{world.entities}</td><td class="tabular">{world.loaded_chunks}</td></tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              {/if}
            </div>
          </div>
          <p class="chart-note"><Info size={12} /> Source: Mallard Bridge telemetry on Paper · snapshot {telemetry.captured_at_ms ? formatTime(new Date(telemetry.captured_at_ms).toISOString()) : 'just now'} · player ping shown in Players profiles.</p>
        {/if}
      </section>

      <section class="section retained-section">
        <div class="section-head">
          <div>
            <h2><Clock3 size={15} /> Retained history · Mallard store</h2>
            <p class="sub">
              Separate bounded SQLite metrics store with 15m, 1h, 6h, 24h, 7d and 30d ranges plus a custom window. Older ranges average into buckets; missing samples stay as gaps, never zero. Paper, world and JVM series come from Mallard Bridge telemetry when live.
            </p>
          </div>
          <div class="range-tools">
            <div class="range-tabs" role="tablist" aria-label="Retained history range">
              {#each histRanges as r (r)}
                <button class="range-tab" class:active={histRange === r} role="tab" aria-selected={histRange === r} onclick={() => setHistRange(r)}>{r}</button>
              {/each}
            </div>
            <button class="btn small custom-range-toggle" class:active={histRange === 'custom' || customOpen} onclick={toggleCustomPanel} aria-expanded={customOpen} title="Choose a custom retained history window">
              <Clock3 size={12} /> Custom range
            </button>
          </div>
        </div>
        {#if customOpen}
          <div class="custom-range-panel">
            <label class="field">
              <span>From</span>
              <input type="datetime-local" bind:value={customFromInput} disabled={histLoading} />
            </label>
            <label class="field">
              <span>To</span>
              <input type="datetime-local" bind:value={customToInput} disabled={histLoading} />
            </label>
            <div class="custom-range-actions">
              <button class="btn btn-primary small" onclick={applyCustomRange} disabled={histLoading}>Apply</button>
              <button class="btn small" onclick={clearCustomRange} disabled={histLoading}>Clear</button>
            </div>
            {#if customError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{customError}</span></div>{/if}
          </div>
        {/if}
        <div class="chart-mode-tabs" role="tablist" aria-label="Retained history chart mode">
          {#each chartModes as m (m.key)}
            <button class="chart-mode-tab" class:active={chartMode === m.key} role="tab" aria-selected={chartMode === m.key} onclick={() => (chartMode = m.key)}>{m.label}</button>
          {/each}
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
                <strong>No retained samples in {histRange === 'custom' ? 'this custom window' : `this ${histRange} range`} yet</strong>
                <p>Mallard's background collector records a host and per-server sample every {hist.sample_interval_seconds ?? 30}s and keeps {hist.retention_days ?? 30} days. New samples appear here automatically.</p>
              </div>
            </div>
          {:else if PerformanceChart}
            <div class="chart-box">
              <PerformanceChart points={hist.points} theme={themeState.theme} range={histRange} mode={chartMode} events={hist.events ?? []} onPointClick={handlePointClick} />
            </div>
          {:else}
            <div class="empty"><LoaderCircle size={17} class="spin" /><div><strong>Loading chart modules…</strong><p>The retained samples are ready; chart modules load on demand.</p></div></div>
          {/if}
          {#if hist.points.length > 0}
            <p class="chart-note">
              <Clock3 size={12} /> {hist.points.length} buckets from {hist.samples} samples · {histRange === 'custom' ? `custom (${customRangeText})` : histRange} · bucket {hist.bucket_seconds}s · source: Mallard retention store
              {#if hist.oldest_sample}<span>· oldest retained {formatTime(hist.oldest_sample)}</span>{/if}
              {#if hist.last_collected}<span>· last collected {relativeTime(hist.last_collected)}</span>{/if}
              {#if hist.stale}<span class="stale">· retained history is stale</span>{/if}
            </p>
            {#if seriesSourceNote}
              <p class="chart-note"><Info size={12} /> {seriesSourceNote}</p>
            {/if}
            {#if histEvents.length > 0}
              <div class="alert-events">
                <h3><AlertTriangle size={13} /> Alert events in range <span class="count-pill">{histEvents.length}</span></h3>
                <div class="alert-events-list">
                  {#each histEvents as ev, i (ev.id ?? `${ev.ts ?? ev.time ?? i}-${ev.rule_id ?? ''}-${i}`)}
                    <div class="alert-event-chip" class:firing={ev.kind === 'firing'} class:resolved={ev.kind === 'resolved'}>
                      <span class="event-time">{eventTimeLabel(ev)}</span>
                      <span class="pill" class:pill-danger={ev.kind === 'firing'} class:pill-ok={ev.kind === 'resolved'}>{ev.kind ?? 'event'}</span>
                      <span class="event-msg">{ev.message || ev.rule_id || 'Alert event'}</span>
                    </div>
                  {/each}
                </div>
              </div>
            {:else}
              <p class="chart-note"><Info size={12} /> No alert events in this range.</p>
            {/if}
          {/if}
        {/if}
      </section>

      {#if selectedSpike !== null || correlationLoading || correlationError}
        <section class="section correlation-panel">
          <div class="section-head">
            <div>
              <h2><Activity size={15} /> Event correlation</h2>
              <p class="sub">
                {#if corrSpikeTime}
                  Spike {corrSpikeTime} · ±{correlation?.window_seconds ?? 60}s window · nearest retained sample, alerts and nearby console lines
                {/if}
              </p>
            </div>
            <div class="corr-head-actions">
              <button class="icon-btn" onclick={clearSpike} aria-label="Clear correlation selection" title="Clear selection"><X size={15} /></button>
            </div>
          </div>
          {#if correlationLoading && !correlation}
            <div class="loading"><LoaderCircle size={16} class="spin" /> Correlating metrics, alerts and console lines…</div>
          {:else if correlationError}
            <div class="empty compact error"><AlertTriangle size={16} /><div><strong>Could not load event correlation</strong><p>{correlationError}</p></div></div>
          {:else if correlation}
            <div class="corr-grid">
              <div class="corr-stat"><span>Nearest sample</span><strong>{sampleTimeLabel(corrSample)}</strong></div>
              <div class="corr-stat"><span>Process CPU</span><strong class="tabular">{corrSample ? fmtNum(corrSample.cpu, 1, '%') : 'Not reported'}</strong></div>
              <div class="corr-stat"><span>Process memory</span><strong class="tabular">{corrSample ? fmtNum(corrSample.mem_percent, 1, '%') : 'Not reported'}</strong></div>
              <div class="corr-stat"><span>Players online</span><strong class="tabular">{corrSample && corrSample.online !== null && corrSample.online !== undefined ? `${corrSample.online}${corrSample.max !== null && corrSample.max !== undefined ? ` / ${corrSample.max}` : ''}` : 'Not reported'}</strong></div>
              <div class="corr-stat"><span>TPS (1m / 5m / 15m)</span><strong class="tabular">{corrSample && hasAny(corrSample.tps, corrSample.tps_5m, corrSample.tps_15m) ? `${fmtMaybe(corrSample.tps, 2)} / ${fmtMaybe(corrSample.tps_5m, 2)} / ${fmtMaybe(corrSample.tps_15m, 2)}` : 'Not reported'}</strong></div>
              <div class="corr-stat"><span>MSPT</span><strong class="tabular">{corrSample ? fmtNum(corrSample.mspt, 2, ' ms') : 'Not reported'}</strong></div>
              <div class="corr-stat"><span>Entities / chunks</span><strong class="tabular">{corrSample && hasAny(corrSample.entities, corrSample.chunks) ? `${fmtMaybe(corrSample.entities, 0)} / ${fmtMaybe(corrSample.chunks, 0)}` : 'Not reported'}</strong></div>
              <div class="corr-stat"><span>JVM heap used / max</span><strong class="tabular">{corrSample && hasAny(corrSample.jvm_used_mb, corrSample.jvm_max_mb) ? `${fmtMaybe(corrSample.jvm_used_mb, 0)} / ${fmtMaybe(corrSample.jvm_max_mb, 0)} MB` : 'Not reported'}</strong></div>
            </div>
            <div class="corr-cols">
              <div class="corr-block">
                <h3><AlertTriangle size={13} /> Alert events in window</h3>
                {#if corrActive.length > 0}
                  <div class="corr-active-list">
                    {#each corrActive as alert, i (alert.key ?? `${alert.rule_id ?? 'alert'}-${i}`)}
                      <div class="corr-active"><span class="pill pill-warn">Active</span><strong>{alert.label ?? alert.rule_id ?? 'Alert'}</strong>{#if alert.message}<span>{alert.message}</span>{/if}</div>
                    {/each}
                  </div>
                {/if}
                {#if corrEvents.length === 0}
                  <p class="spark-empty">No alert events in this window.</p>
                {:else}
                  <ul class="corr-event-list">
                    {#each corrEvents as ev, i (ev.id ?? `${ev.ts ?? ev.time ?? i}-${ev.rule_id ?? ''}-${i}`)}
                      <li>
                        <span class="event-time">{eventTimeLabel(ev)}</span>
                        <span class="pill" class:pill-danger={ev.kind === 'firing'} class:pill-ok={ev.kind === 'resolved'}>{ev.kind ?? 'event'}</span>
                        <span class="corr-event-msg">{ev.message || ev.rule_id || 'Alert event'}</span>
                      </li>
                    {/each}
                  </ul>
                {/if}
              </div>
              <div class="corr-block">
                <h3><TerminalSquare size={13} /> Console lines in window</h3>
                {#if correlation.logs_allowed === false}
                  <div class="empty compact"><LockKeyhole size={15} /><div><strong>Logs permission required</strong><p>Console lines are not shared with this account. Metrics and alert correlation remain available.</p></div></div>
                {:else if corrConsole.length === 0}
                  <p class="spark-empty">No console lines in this window.</p>
                {:else}
                  <div class="corr-console mono scroll-thin">
                    {#each corrConsole as line, i (i)}
                      {@const lvl = line.level && ['info', 'warn', 'error', 'debug'].includes(line.level) ? line.level : parseLogLevel(line.text)}
                      <div class="corr-console-row" class:error={lvl === 'error'} class:warn={lvl === 'warn'} class:debug={lvl === 'debug'}>
                        <span class="corr-time">{consoleTime(line)}</span>
                        <span class="corr-level">{lvl}</span>
                        <span class="corr-text">{line.text}</span>
                      </div>
                    {/each}
                  </div>
                {/if}
              </div>
            </div>
            <div class="corr-actions">
              <button class="btn btn-primary" onclick={startSpark} disabled={correlationSparkDisabled} title={correlationSparkHint || 'Start a spark profiler session'}>
                {#if sparkBusy}<LoaderCircle size={13} class="spin" /> Starting…{:else}<Play size={13} /> Start spark profile{/if}
              </button>
              <button class="btn" onclick={() => navigate(`/mallard/servers/${serverId}/console`)}><TerminalSquare size={13} /> Open console</button>
              <button class="btn" onclick={clearSpike}><X size={13} /> Clear selection</button>
              {#if correlationSparkHint}<span class="corr-hint"><Info size={12} /> {correlationSparkHint}</span>{/if}
            </div>
          {/if}
        </section>
      {/if}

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
              <p class="sub">From Crafty's recent console buffer ({data.recent_logs.length} lines). Click a spike in the retained chart to correlate metrics, alerts and nearby console lines.</p>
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
  .value.ok { color: var(--accent-bright); }
  .telemetry-card { margin-bottom: 20px; padding: 13px 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); }
  .telemetry-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; margin-bottom: 10px; }
  .tel-stat { display: grid; gap: 2px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); min-width: 0; }
  .tel-stat span { color: var(--faint); font-size: 10px; }
  .tel-stat strong { font-size: 12.5px; font-weight: 610; color: var(--text-soft); overflow-wrap: anywhere; }
  .telemetry-detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .telemetry-detail-grid h3 { margin: 0 0 5px; font-size: 11px; font-weight: 600; color: var(--muted); }
  .tel-table-wrap { border: 1px solid var(--border); border-radius: 7px; overflow-x: auto; background: var(--bg-elevated); }
  .tel-table { width: 100%; border-collapse: collapse; font-size: 11px; }
  .tel-table th { text-align: left; padding: 5px 7px; color: var(--faint); font-size: 9.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; border-bottom: 1px solid var(--border); white-space: nowrap; }
  .tel-table td { padding: 5px 7px; border-bottom: 1px solid var(--border); color: var(--text-soft); white-space: nowrap; }
  .tel-table tr:last-child td { border-bottom: none; }
  .retained-section { margin-bottom: 4px; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .range-tools { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: 6px; flex: none; }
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
  .alert-events { margin-top: 10px; }
  .alert-events h3 { display: flex; align-items: center; gap: 6px; margin: 0 0 6px; font-size: 11.5px; font-weight: 610; color: var(--text-soft); }
  .alert-events h3 :global(svg) { color: var(--muted); }
  .count-pill { padding: 1px 6px; border-radius: 999px; background: var(--surface-active); color: var(--muted); font-size: 10px; font-weight: 600; }
  .alert-events-list { display: grid; gap: 4px; max-height: 180px; overflow-y: auto; }
  .alert-event-chip { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; padding: 5px 7px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); font-size: 11px; color: var(--text-soft); }
  .alert-event-chip.firing { border-left: 2px solid var(--danger); }
  .alert-event-chip.resolved { border-left: 2px solid var(--accent); }
  .event-time { color: var(--faint); font-size: 10px; font-family: var(--font-mono); white-space: nowrap; }
  .event-msg { min-width: 0; overflow-wrap: anywhere; }
  .correlation-panel { margin-bottom: 22px; padding: 13px 14px; border: 1px solid var(--border-strong); border-radius: 10px; background: var(--surface); }
  .corr-head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .corr-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 7px; margin-bottom: 12px; }
  .corr-stat { display: grid; gap: 2px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); min-width: 0; }
  .corr-stat span { color: var(--faint); font-size: 10px; }
  .corr-stat strong { font-size: 11.5px; font-weight: 590; color: var(--text-soft); overflow-wrap: anywhere; }
  .corr-cols { display: grid; grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr); gap: 14px; }
  .corr-block { min-width: 0; }
  .corr-block h3 { display: flex; align-items: center; gap: 6px; margin: 0 0 6px; font-size: 11.5px; font-weight: 610; color: var(--text-soft); }
  .corr-block h3 :global(svg) { color: var(--muted); }
  .corr-active-list { display: grid; gap: 4px; margin-bottom: 7px; }
  .corr-active { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; padding: 5px 7px; border: 1px solid color-mix(in srgb, var(--warning) 30%, transparent); border-radius: 6px; background: color-mix(in srgb, var(--warning) 8%, transparent); font-size: 11px; }
  .corr-event-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; max-height: 190px; overflow-y: auto; }
  .corr-event-list li { display: flex; align-items: flex-start; flex-wrap: wrap; gap: 6px; padding: 5px 7px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); font-size: 11px; color: var(--text-soft); }
  .corr-event-msg { flex: 1; min-width: 140px; overflow-wrap: anywhere; }
  .corr-console { border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); max-height: 210px; overflow: auto; padding: 5px 0; font-size: 10.5px; line-height: 1.55; }
  .corr-console-row { display: flex; gap: 7px; padding: 1px 8px; color: var(--log-info); min-width: max-content; }
  .corr-console-row.warn { color: var(--log-warn); }
  .corr-console-row.error { color: var(--log-error); }
  .corr-console-row.debug { color: var(--log-debug); }
  .corr-time { color: var(--faint); flex: none; }
  .corr-level { width: 34px; flex: none; font-size: 9px; font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; }
  .corr-text { white-space: pre; }
  .corr-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; margin-top: 12px; padding-top: 11px; border-top: 1px solid var(--border); }
  .corr-hint { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; color: var(--faint); font-size: 10.5px; }
  .corr-hint :global(svg) { flex: none; }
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
    .telemetry-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .telemetry-detail-grid { grid-template-columns: 1fr; }
    .corr-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .corr-cols { grid-template-columns: 1fr; }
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
    .range-tools { justify-content: flex-start; }
    .custom-range-panel { align-items: stretch; flex-direction: column; }
    .custom-range-panel .field { width: 100%; }
    .custom-range-panel input { width: 100%; box-sizing: border-box; }
    .custom-range-actions .btn { flex: 1; justify-content: center; }
    .corr-actions .btn { flex: 1; justify-content: center; }
    .corr-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
</style>
