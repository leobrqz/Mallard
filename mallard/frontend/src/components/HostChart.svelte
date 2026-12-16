<script lang="ts">
  import { onMount } from 'svelte';
  import * as echarts from 'echarts/core';
  import { LineChart } from 'echarts/charts';
  import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components';
  import { CanvasRenderer } from 'echarts/renderers';
  import { bytes } from '../lib/format';

  echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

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

  let {
    points,
    theme,
    range,
    mode = 'overview'
  }: {
    points: HostHistoryPoint[];
    theme: 'dark' | 'light';
    range: string;
    mode?: HostChartMode;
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

  function pointTs(p: HostHistoryPoint): number | null {
    const direct = nullable(p.ts);
    if (direct !== null) return direct;
    if (p.t) {
      const parsed = Date.parse(p.t);
      if (Number.isFinite(parsed)) return parsed / 1000;
    }
    return null;
  }

  function modeHasData(m: HostChartMode, pts: HostHistoryPoint[]): boolean {
    if (!pts.length) return false;
    if (m === 'disk') return pts.some((p) => nullable(p.disk_read_bps) !== null || nullable(p.disk_write_bps) !== null);
    if (m === 'network') return pts.some((p) => nullable(p.net_sent_bps) !== null || nullable(p.net_recv_bps) !== null);
    return pts.some((p) => nullable(p.cpu) !== null || nullable(p.mem_percent) !== null || nullable(p.disk_free_percent) !== null);
  }

  const emptyNote = $derived.by(() => {
    if (!points.length) return '';
    if (mode === 'disk' && !modeHasData('disk', points)) return 'No retained disk I/O samples in this range';
    if (mode === 'network' && !modeHasData('network', points)) return 'No retained network samples in this range';
    if (mode === 'overview' && !modeHasData('overview', points)) return 'No retained CPU or memory samples in this range';
    return '';
  });

  const ariaLabel = $derived.by(() => {
    if (mode === 'disk') return 'Host history chart: disk read and write bytes per second';
    if (mode === 'network') return 'Host history chart: network sent and received bytes per second';
    return 'Host history chart: host CPU percent, memory percent and free disk percent';
  });

  function fmtValue(value: unknown, unit: '%' | 'bps'): string {
    if (value === null || value === undefined || value === '-' || value === '') return 'not reported';
    const n = Number(value);
    if (!Number.isFinite(n)) return String(value);
    if (unit === '%') return `${n.toFixed(2)}%`;
    return `${bytes(n)}/s`;
  }

  function render() {
    if (!el) return;
    if (!chart) chart = echarts.init(el, undefined, { renderer: 'canvas' });
    if (!points.length || !modeHasData(mode, points)) {
      chart.clear();
      return;
    }

    const accent = cssVar('--accent', '#10b981');
    const accentBright = cssVar('--accent-bright', '#34d399');
    const info = cssVar('--info', '#6cb6ff');
    const warn = cssVar('--warn', '#e6a23c');
    const muted = cssVar('--muted', '#8b9994');
    const faint = cssVar('--faint', '#5e6b66');
    const border = cssVar('--border', '#1e2724');
    const surface = cssVar('--surface', '#111614');
    const text = cssVar('--text', '#e8efec');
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
    const isPercent = mode === 'overview';
    const makeSeries = (name: string, data: (number | null)[], color: string, yAxisIndex: number, area = false, dashed = false) => ({
      name,
      type: 'line',
      yAxisIndex,
      data,
      smooth: 0.2,
      showSymbol,
      symbolSize: 3,
      lineStyle: { color, width: area ? 1.8 : 1.4, ...(dashed ? { type: 'dashed' } : {}) },
      itemStyle: { color },
      ...(area
        ? {
            areaStyle: {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: accent + '33' },
                { offset: 1, color: accent + '00' }
              ])
            }
          }
        : {}),
      connectNulls: false,
      tooltip: { valueFormatter: (v: unknown) => fmtValue(v, isPercent ? '%' : 'bps') }
    });

    let yAxis: any[];
    let series: any[];

    if (mode === 'disk') {
      yAxis = [
        {
          type: 'value',
          min: 0,
          splitNumber: 4,
          axisLabel: {
            color: faint,
            fontSize: 10,
            formatter: (v: number) => `${bytes(v)}/s`
          },
          splitLine: { lineStyle: { color: border, type: 'dashed' } }
        }
      ];
      series = [
        makeSeries('Disk read', points.map((p) => nullable(p.disk_read_bps)), accentBright, 0, true),
        makeSeries('Disk write', points.map((p) => nullable(p.disk_write_bps)), warn, 0)
      ];
    } else if (mode === 'network') {
      yAxis = [
        {
          type: 'value',
          min: 0,
          splitNumber: 4,
          axisLabel: {
            color: faint,
            fontSize: 10,
            formatter: (v: number) => `${bytes(v)}/s`
          },
          splitLine: { lineStyle: { color: border, type: 'dashed' } }
        }
      ];
      series = [
        makeSeries('Network received', points.map((p) => nullable(p.net_recv_bps)), info, 0, true),
        makeSeries('Network sent', points.map((p) => nullable(p.net_sent_bps)), violet, 0)
      ];
    } else {
      yAxis = [
        {
          type: 'value',
          min: 0,
          max: 100,
          splitNumber: 4,
          axisLabel: { color: faint, fontSize: 10, formatter: '{value}%' },
          splitLine: { lineStyle: { color: border, type: 'dashed' } }
        }
      ];
      series = [
        makeSeries('Host CPU %', points.map((p) => nullable(p.cpu)), accentBright, 0, true),
        makeSeries('Host memory %', points.map((p) => nullable(p.mem_percent)), info, 0),
        makeSeries('Disk free %', points.map((p) => nullable(p.disk_free_percent)), warn, 0, false, true)
      ];
    }

    chart.setOption(
      {
        animationDuration: 240,
        backgroundColor: 'transparent',
        grid: { left: 56, right: 18, top: 34, bottom: 26 },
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
          valueFormatter: (value: unknown) => fmtValue(value, isPercent ? '%' : 'bps')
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
    height: 270px;
  }
  .chart-empty-note {
    margin: 4px 0 4px;
    text-align: center;
    color: var(--muted);
    font-size: 11.5px;
  }
  @media (max-width: 640px) {
    .chart {
      height: 230px;
    }
  }
</style>
