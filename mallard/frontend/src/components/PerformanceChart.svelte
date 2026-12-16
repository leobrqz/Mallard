<script lang="ts">
  import { onMount } from 'svelte';
  import * as echarts from 'echarts/core';
  import { LineChart } from 'echarts/charts';
  import { GridComponent, TooltipComponent, LegendComponent, MarkLineComponent } from 'echarts/components';
  import { CanvasRenderer } from 'echarts/renderers';
  import type { HistoryPoint } from '../lib/types';

  echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, MarkLineComponent, CanvasRenderer]);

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

  let {
    points,
    theme,
    range,
    mode = 'process',
    events = [],
    onPointClick
  }: {
    points: PerfHistoryPoint[];
    theme: 'dark' | 'light';
    range: string;
    mode?: ChartMode;
    events?: PerfAlertEvent[];
    onPointClick?: (payload: { ts: number; t?: string | null }) => void;
  } = $props();

  let el = $state<HTMLDivElement | null>(null);
  let chart: echarts.ECharts | null = null;
  let resizeObserver: ResizeObserver | null = null;

  function cssVar(name: string, fallback: string): string {
    if (typeof document === 'undefined') return fallback;
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
  }

  function nullable(value: unknown): number | null {
    if (value === null || value === undefined) return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  function pointTs(p: PerfHistoryPoint): number | null {
    const direct = nullable(p.ts);
    if (direct !== null) return direct;
    if (p.t) {
      const parsed = Date.parse(p.t);
      if (Number.isFinite(parsed)) return parsed / 1000;
    }
    return null;
  }

  function eventTs(ev: PerfAlertEvent): number | null {
    const direct = nullable(ev.ts);
    if (direct !== null) return direct;
    if (ev.time) {
      const parsed = Date.parse(ev.time);
      if (Number.isFinite(parsed)) return parsed / 1000;
    }
    return null;
  }

  function modeHasData(m: ChartMode, pts: PerfHistoryPoint[]): boolean {
    if (!pts.length) return false;
    if (m === 'paper') return pts.some((p) => nullable(p.tps) !== null || nullable(p.tps_5m) !== null || nullable(p.tps_15m) !== null || nullable(p.mspt) !== null);
    if (m === 'world') return pts.some((p) => nullable(p.entities) !== null || nullable(p.chunks) !== null);
    if (m === 'jvm') return pts.some((p) => nullable(p.jvm_used_mb) !== null || nullable(p.jvm_max_mb) !== null || nullable(p.gc_runs) !== null);
    return pts.length > 0;
  }

  const emptyNote = $derived.by(() => {
    if (!points.length) return '';
    if (mode === 'paper' && !modeHasData('paper', points)) return 'No retained Paper telemetry in this range';
    if (mode === 'world' && !modeHasData('world', points)) return 'No retained world telemetry in this range';
    if (mode === 'jvm' && !modeHasData('jvm', points)) return 'No retained JVM telemetry in this range';
    return '';
  });

  const ariaLabel = $derived.by(() => {
    if (mode === 'paper') return 'Performance chart: Paper ticks per second and milliseconds per tick';
    if (mode === 'world') return 'Performance chart: loaded entities and chunks';
    if (mode === 'jvm') return 'Performance chart: JVM heap usage and garbage collection runs';
    return 'Performance chart: process CPU percent, process memory percent and players online';
  });

  function tooltipValue(value: unknown, unit: string): string {
    if (value === null || value === undefined || value === '-' || value === '') return 'not reported';
    const n = Number(value);
    if (!Number.isFinite(n)) return String(value);
    if (unit === '%') return `${n.toFixed(2)}%`;
    if (unit === 'ms') return `${n.toFixed(2)} ms`;
    if (unit === 'tps') return `${n.toFixed(2)} TPS`;
    if (unit === 'MB') return `${n.toFixed(1)} MB`;
    if (unit === 'count') return `${n}`;
    return `${n}`;
  }

  function truncateLabel(text: string, max = 18): string {
    const clean = text.replace(/\s+/g, ' ').trim();
    return clean.length > max ? `${clean.slice(0, max - 1)}…` : clean;
  }

  function render() {
    if (!el) return;
    if (!chart) chart = echarts.init(el, undefined, { renderer: 'canvas' });
    if (!points.length || !modeHasData(mode, points)) {
      chart.clear();
      chart.off('click');
      return;
    }

    const accent = cssVar('--accent', '#10b981');
    const accentBright = cssVar('--accent-bright', '#34d399');
    const info = cssVar('--info', '#6cb6ff');
    const warn = cssVar('--warn', '#e6a23c');
    const danger = cssVar('--danger', '#f87171');
    const muted = cssVar('--muted', '#8b9994');
    const faint = cssVar('--faint', '#5e6b66');
    const border = cssVar('--border', '#1e2724');
    const surface = cssVar('--surface', '#111614');
    const text = cssVar('--text', '#e8efec');
    const pink = '#f472b6';
    const violet = '#a78bfa';

    const times = points.map((p) => {
      if (!p.t) return '';
      const d = new Date(p.t);
      if (Number.isNaN(d.getTime())) return '';
      if (range === '7d' || range === '30d') {
        return d.toLocaleString([], { month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
      }
      if (range === 'custom') {
        const first = points[0] ? pointTs(points[0]) : null;
        const last = points[points.length - 1] ? pointTs(points[points.length - 1]) : null;
        if (first !== null && last !== null && last - first > 2 * 86400) {
          return d.toLocaleString([], { month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
        }
      }
      return d.toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
        second: range === '15m' ? '2-digit' : undefined,
        hour12: false
      });
    });

    const showSymbol = points.length < 24;
    let yAxis: any[] = [];
    let series: any[] = [];

    if (mode === 'paper') {
      const tps1 = points.map((p) => nullable(p.tps));
      const tps5 = points.map((p) => nullable(p.tps_5m));
      const tps15 = points.map((p) => nullable(p.tps_15m));
      const mspt = points.map((p) => nullable(p.mspt));
      yAxis = [
        {
          type: 'value',
          min: 0,
          max: 20,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10, formatter: '{value}' },
          splitLine: { lineStyle: { color: border, type: 'dashed' } }
        },
        {
          type: 'value',
          min: 0,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10, formatter: '{value} ms' },
          splitLine: { show: false }
        }
      ];
      series = [
        {
          name: 'TPS 1m',
          type: 'line',
          yAxisIndex: 0,
          data: tps1,
          smooth: 0.2,
          showSymbol,
          symbolSize: 4,
          lineStyle: { color: accentBright, width: 1.8 },
          itemStyle: { color: accentBright },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'tps') }
        },
        {
          name: 'TPS 5m',
          type: 'line',
          yAxisIndex: 0,
          data: tps5,
          smooth: 0.2,
          showSymbol: false,
          lineStyle: { color: info, width: 1.4 },
          itemStyle: { color: info },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'tps') }
        },
        {
          name: 'TPS 15m',
          type: 'line',
          yAxisIndex: 0,
          data: tps15,
          smooth: 0.2,
          showSymbol: false,
          lineStyle: { color: warn, width: 1.4 },
          itemStyle: { color: warn },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'tps') }
        },
        {
          name: 'MSPT',
          type: 'line',
          yAxisIndex: 1,
          data: mspt,
          smooth: 0.2,
          showSymbol: false,
          lineStyle: { color: pink, width: 1.4, type: 'dashed' },
          itemStyle: { color: pink },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'ms') }
        }
      ];
    } else if (mode === 'world') {
      const entities = points.map((p) => nullable(p.entities));
      const chunks = points.map((p) => nullable(p.chunks));
      yAxis = [
        {
          type: 'value',
          min: 0,
          minInterval: 1,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10 },
          splitLine: { lineStyle: { color: border, type: 'dashed' } }
        },
        {
          type: 'value',
          min: 0,
          minInterval: 1,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10 },
          splitLine: { show: false }
        }
      ];
      series = [
        {
          name: 'Entities',
          type: 'line',
          yAxisIndex: 0,
          data: entities,
          smooth: 0.2,
          showSymbol,
          symbolSize: 4,
          lineStyle: { color: accentBright, width: 1.8 },
          itemStyle: { color: accentBright },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'count') }
        },
        {
          name: 'Chunks',
          type: 'line',
          yAxisIndex: 1,
          data: chunks,
          smooth: 0.2,
          showSymbol: false,
          lineStyle: { color: info, width: 1.4 },
          itemStyle: { color: info },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'count') }
        }
      ];
    } else if (mode === 'jvm') {
      const used = points.map((p) => nullable(p.jvm_used_mb));
      const max = points.map((p) => nullable(p.jvm_max_mb));
      const gcRuns = points.map((p) => nullable(p.gc_runs));
      yAxis = [
        {
          type: 'value',
          min: 0,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10, formatter: '{value} MB' },
          splitLine: { lineStyle: { color: border, type: 'dashed' } }
        },
        {
          type: 'value',
          min: 0,
          minInterval: 1,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10 },
          splitLine: { show: false }
        }
      ];
      series = [
        {
          name: 'JVM heap used MB',
          type: 'line',
          yAxisIndex: 0,
          data: used,
          smooth: 0.2,
          showSymbol,
          symbolSize: 4,
          lineStyle: { color: accentBright, width: 1.8 },
          itemStyle: { color: accentBright },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: accent + '33' },
              { offset: 1, color: accent + '00' }
            ])
          },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'MB') }
        },
        {
          name: 'JVM max MB',
          type: 'line',
          yAxisIndex: 0,
          data: max,
          smooth: 0.2,
          showSymbol: false,
          lineStyle: { color: violet, width: 1.3, type: 'dashed' },
          itemStyle: { color: violet },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'MB') }
        },
        {
          name: 'GC runs',
          type: 'line',
          yAxisIndex: 1,
          data: gcRuns,
          step: 'end',
          showSymbol,
          symbolSize: 3,
          lineStyle: { color: warn, width: 1.3 },
          itemStyle: { color: warn },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'count') }
        }
      ];
    } else {
      const cpu = points.map((p) => {
        if (!p.running) return null;
        const n = nullable(p.cpu);
        return n === null ? null : Number(n.toFixed(2));
      });
      const mem = points.map((p) => {
        if (!p.running) return null;
        const n = nullable(p.mem_percent);
        return n === null ? null : Number(n.toFixed(2));
      });
      const players = points.map((p) => (p.running ? nullable(p.online) : null));
      yAxis = [
        {
          type: 'value',
          min: 0,
          max: 100,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10, formatter: '{value}%' },
          splitLine: { lineStyle: { color: border, type: 'dashed' } }
        },
        {
          type: 'value',
          min: 0,
          minInterval: 1,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10 },
          splitLine: { show: false }
        }
      ];
      series = [
        {
          name: 'CPU %',
          type: 'line',
          yAxisIndex: 0,
          data: cpu,
          smooth: 0.2,
          showSymbol,
          symbolSize: 4,
          lineStyle: { color: accentBright, width: 1.8 },
          itemStyle: { color: accentBright },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: accent + '33' },
              { offset: 1, color: accent + '00' }
            ])
          },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, '%') }
        },
        {
          name: 'Memory %',
          type: 'line',
          yAxisIndex: 0,
          data: mem,
          smooth: 0.2,
          showSymbol: false,
          lineStyle: { color: warn, width: 1.5 },
          itemStyle: { color: warn },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, '%') }
        },
        {
          name: 'Players',
          type: 'line',
          yAxisIndex: 1,
          data: players,
          step: 'end',
          showSymbol,
          symbolSize: 3,
          lineStyle: { color: info, width: 1.4 },
          itemStyle: { color: info },
          connectNulls: false,
          tooltip: { valueFormatter: (v: unknown) => tooltipValue(v, 'count') }
        }
      ];
    }

    // Alert firing/resolved markers: nearest point index for each event, capped at 8 to avoid clutter.
    const rawEvents = (events ?? [])
      .filter((ev) => ev && (ev.kind === 'firing' || ev.kind === 'resolved'))
      .map((ev) => ({ ev, ts: eventTs(ev) }))
      .filter((item): item is { ev: PerfAlertEvent; ts: number } => item.ts !== null)
      .sort((a, b) => a.ts - b.ts);

    if (rawEvents.length && series.length) {
      const markers: any[] = [];
      const seenIndexes = new Set<number>();
      for (const item of rawEvents) {
        if (markers.length >= 8) break;
        let bestIdx = -1;
        let bestDelta = Infinity;
        for (let i = 0; i < points.length; i++) {
          const ts = pointTs(points[i]);
          if (ts === null) continue;
          const delta = Math.abs(ts - item.ts);
          if (delta < bestDelta) {
            bestDelta = delta;
            bestIdx = i;
          }
        }
        if (bestIdx < 0 || !times[bestIdx] || seenIndexes.has(bestIdx)) continue;
        seenIndexes.add(bestIdx);
        const resolved = item.ev.kind === 'resolved';
        const color = resolved ? accentBright : danger;
        const label = truncateLabel(item.ev.message || item.ev.rule_id || (resolved ? 'resolved' : 'alert'));
        markers.push({
          xAxis: times[bestIdx],
          label: {
            show: true,
            formatter: `${resolved ? '✓' : '!'} ${label}`,
            color,
            fontSize: 9,
            position: 'insideEndTop'
          },
          lineStyle: { color, type: 'dashed', width: 1 }
        });
      }
      if (markers.length) {
        series[0].markLine = {
          symbol: ['none', 'none'],
          silent: true,
          animation: false,
          data: markers
        };
      }
    }

    for (const item of series as any[]) {
      if (item && item.type === 'line') item.triggerLineEvent = true;
    }

    chart.setOption(
      {
        animationDuration: 240,
        backgroundColor: 'transparent',
        grid: { left: 48, right: 44, top: 36, bottom: 26 },
        legend: {
          show: true,
          top: 0,
          right: 0,
          itemWidth: 8,
          itemHeight: 8,
          icon: 'circle',
          textStyle: { color: muted, fontSize: 10.5, fontFamily: 'Inter Variable, Inter, sans-serif' }
        },
        tooltip: {
          trigger: 'axis',
          backgroundColor: surface,
          borderColor: border,
          borderWidth: 1,
          padding: [8, 10],
          textStyle: { color: text, fontSize: 11.5, fontFamily: 'Inter Variable, Inter, sans-serif' },
          axisPointer: { type: 'line', lineStyle: { color: faint, width: 1, type: 'dashed' } },
          valueFormatter: (value: unknown) => (value === null || value === undefined ? 'not reported' : String(value))
        },
        xAxis: {
          type: 'category',
          boundaryGap: false,
          data: times,
          axisLine: { lineStyle: { color: border } },
          axisTick: { show: false },
          axisLabel: { color: faint, fontSize: 10, fontFamily: 'JetBrains Mono Variable, monospace', hideOverlap: true }
        },
        yAxis,
        series,
        textStyle: { color: text }
      },
      true
    );

    chart.off('click');
    chart.on('click', (params: any) => {
      if (!onPointClick) return;
      if (params?.componentType !== 'series') return;
      if (params.dataIndex === null || params.dataIndex === undefined) return;
      const pt = points[params.dataIndex];
      if (!pt) return;
      const ts = pointTs(pt);
      if (ts === null || !Number.isFinite(ts)) return;
      onPointClick({ ts, t: pt.t ?? null });
    });
  }

  onMount(() => {
    render();
    if (el) {
      resizeObserver = new ResizeObserver(() => chart?.resize());
      resizeObserver.observe(el);
    }
    return () => {
      resizeObserver?.disconnect();
      chart?.dispose();
      chart = null;
    };
  });

  $effect(() => {
    points;
    theme;
    range;
    mode;
    events;
    onPointClick;
    render();
  });
</script>

<div class="chart" bind:this={el} role="img" aria-label={ariaLabel}></div>
{#if emptyNote}
  <p class="chart-empty-note">{emptyNote}</p>
{/if}

<style>
  .chart {
    width: 100%;
    height: 300px;
  }
  .chart-empty-note {
    margin: 4px 0 4px;
    text-align: center;
    color: var(--muted);
    font-size: 11.5px;
  }
  @media (max-width: 640px) {
    .chart {
      height: 250px;
    }
  }
</style>
