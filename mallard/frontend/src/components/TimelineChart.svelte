<script lang="ts">
  import { onMount } from 'svelte';
  import * as echarts from 'echarts/core';
  import { LineChart } from 'echarts/charts';
  import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components';
  import { CanvasRenderer } from 'echarts/renderers';
  import type { HistoryPoint } from '../lib/types';

  echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

  let {
    points,
    theme,
    range
  }: {
    points: HistoryPoint[];
    theme: 'dark' | 'light';
    range: string;
  } = $props();

  let el = $state<HTMLDivElement | null>(null);
  let chart: echarts.ECharts | null = null;
  let resizeObserver: ResizeObserver | null = null;

  const rangeLabel: Record<string, string> = {
    '15m': 'last 15 minutes',
    '1h': 'last hour',
    '6h': 'last 6 hours',
    '24h': 'last 24 hours'
  };

  function cssVar(name: string, fallback: string): string {
    if (typeof document === 'undefined') return fallback;
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
  }

  function render() {
    if (!el) return;
    if (!chart) chart = echarts.init(el, undefined, { renderer: 'canvas' });
    if (!points.length) {
      chart.clear();
      return;
    }
    const accent = cssVar('--accent', '#10b981');
    const accentBright = cssVar('--accent-bright', '#34d399');
    const info = cssVar('--info', '#6cb6ff');
    const muted = cssVar('--muted', '#8b9994');
    const faint = cssVar('--faint', '#5e6b66');
    const border = cssVar('--border', '#1e2724');
    const surface = cssVar('--surface', '#111614');
    const text = cssVar('--text', '#e8efec');
    const soft = cssVar('--text-soft', '#c2cec9');

    const times = points.map((p) =>
      p.t
        ? new Date(p.t).toLocaleTimeString([], {
            hour: '2-digit',
            minute: '2-digit',
            second: range === '15m' ? '2-digit' : undefined,
            hour12: false
          })
        : ''
    );
    const cpu = points.map((p) => (p.running ? Number(p.cpu.toFixed(2)) : null));
    const players = points.map((p) => (p.running ? p.online : null));

    chart.setOption(
      {
        animationDuration: 260,
        backgroundColor: 'transparent',
        grid: { left: 42, right: 38, top: 28, bottom: 24 },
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
          valueFormatter: (value: unknown) => (value === null || value === undefined ? 'not running' : String(value))
        },
        xAxis: {
          type: 'category',
          boundaryGap: false,
          data: times,
          axisLine: { lineStyle: { color: border } },
          axisTick: { show: false },
          axisLabel: { color: faint, fontSize: 10, fontFamily: 'JetBrains Mono Variable, monospace', hideOverlap: true }
        },
        yAxis: [
          {
            type: 'value',
            min: 0,
            splitNumber: 3,
            axisLabel: { color: faint, fontSize: 10, formatter: '{value}%' },
            splitLine: { lineStyle: { color: border, type: 'dashed' } }
          },
          {
            type: 'value',
            min: 0,
            minInterval: 1,
            splitNumber: 3,
            axisLabel: { color: faint, fontSize: 10 },
            splitLine: { show: false }
          }
        ],
        series: [
          {
            name: 'Process CPU',
            type: 'line',
            yAxisIndex: 0,
            data: cpu,
            smooth: 0.25,
            showSymbol: points.length < 20,
            symbolSize: 4,
            lineStyle: { color: accentBright, width: 1.8 },
            itemStyle: { color: accentBright },
            areaStyle: {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: accent + '3d' },
                { offset: 1, color: accent + '00' }
              ])
            },
            connectNulls: false
          },
          {
            name: 'Players online',
            type: 'line',
            yAxisIndex: 1,
            data: players,
            step: 'end',
            showSymbol: points.length < 20,
            symbolSize: 3,
            lineStyle: { color: info, width: 1.4, opacity: 0.9 },
            itemStyle: { color: info },
            connectNulls: false
          }
        ],
        textStyle: { color: soft }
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
    render();
  });
</script>

<div class="chart-wrap">
  <div class="chart" bind:this={el} role="img" aria-label={`Performance timeline for the ${rangeLabel[range] ?? range}: process CPU and players online`}></div>
</div>

<style>
  .chart-wrap {
    width: 100%;
    min-height: 190px;
  }
  .chart {
    width: 100%;
    height: 190px;
  }
</style>
