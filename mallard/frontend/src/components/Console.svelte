<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    ArrowDown,
    ArrowDownToLine,
    Check,
    ChevronRight,
    CircleDot,
    Clipboard,
    CornerDownLeft,
    Filter,
    Hash,
    Info,
    LoaderCircle,
    LockKeyhole,
    Pause,
    Play,
    PlugZap,
    RefreshCw,
    Search,
    Send,
    TerminalSquare,
    Users,
    Wifi,
    WifiOff,
    X
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import {
    applySuggestion,
    buildCompletion,
    highlightLine,
    splitCommand,
    type Suggestion
  } from '../lib/completion';
  import { toast } from '../lib/ui.svelte';
  import type { ConsoleContext, LogLine, MeData, OverviewData, ServerRow } from '../lib/types';
  import { parseLogLevel } from '../lib/format';

  let {
    me,
    server,
    serverId,
    onRefresh
  }: {
    me: MeData;
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  const ROW_HEIGHT = 22;
  const SENSITIVE = new Set([
    'op', 'deop', 'ban', 'pardon', 'ban-ip', 'pardon-ip', 'kick', 'whitelist', 'stop',
    'restart', 'say', 'tell', 'msg', 'w', 'title', 'bossbar', 'publish', 'reload'
  ]);

  let ctx = $state<ConsoleContext | null>(null);
  let loading = $state(true);
  let loadError = $state('');
  let accessDenied = $state(false);
  let lines = $state<LogLine[]>([]);
  let nextId = 1;
  let maxLines = $state(1000);

  let wsState = $state<'connecting' | 'connected' | 'reconnecting' | 'offline' | 'denied'>('offline');
  let reconnectAttempt = $state(0);
  let reconnectAt = $state<number | null>(null);
  let ws: WebSocket | null = null;
  let disposed = false;
  let hadConnected = false;
  let reconnectTimer: number | null = null;
  let pingTimer: number | null = null;
  let statusTimer: number | null = null;
  let countdownTimer: number | null = null;

  let filter = $state<'all' | 'info' | 'warn' | 'error' | 'debug'>('all');
  let search = $state('');
  let paused = $state(false);
  let newSincePaused = $state(0);
  let scrollEl = $state<HTMLDivElement | null>(null);
  let viewTop = $state(0);
  let viewHeight = $state(600);
  let programmatic = $state(false);
  let resizeObserver: ResizeObserver | null = null;

  let command = $state('');
  let cursor = $state(0);
  let inputFocused = $state(false);
  let dismissed = $state(false);
  let activeIndex = $state(0);
  let inputEl = $state<HTMLInputElement | null>(null);
  let highlightInner = $state<HTMLSpanElement | null>(null);
  let history = $state<string[]>([]);
  let historyIndex = $state(-1);
  let historyDraft = $state('');
  let recent = $state<string[]>([]);
  let sending = $state(false);
  let sendError = $state('');
  let copied = $state(false);
  let clockTick = $state(0);

  const perms = $derived(ctx?.permissions ?? server?.permissions ?? null);
  const running = $derived(Boolean(ctx?.stats.running ?? server?.running));
  const canViewLogs = $derived(Boolean(perms && (perms.logs || perms.terminal)));
  const canCommand = $derived(Boolean(perms?.commands));
  const canLive = $derived(Boolean(perms?.terminal));
  const liveReady = $derived(canLive ? wsState === 'connected' : true);
  const canSend = $derived(
    Boolean(ctx && canCommand && running && liveReady && command.trim().length > 0 && !sending && command.length <= 512)
  );
  const usingLocalBridge = $derived(Boolean(ctx && !ctx.bridge.available));
  const catalogKnown = $derived(Boolean(ctx?.server.version) && !ctx?.catalog.assumed_version);

  const filtered = $derived.by(() => {
    const q = search.trim().toLowerCase();
    return lines.filter((line) => {
      if (filter !== 'all' && line.level !== filter) return false;
      if (q && !line.text.toLowerCase().includes(q)) return false;
      return true;
    });
  });

  const counts = $derived.by(() => {
    const c = { all: lines.length, info: 0, warn: 0, error: 0, debug: 0 };
    for (const line of lines) {
      if (line.level === 'info') c.info++;
      else if (line.level === 'warn') c.warn++;
      else if (line.level === 'error') c.error++;
      else if (line.level === 'debug') c.debug++;
    }
    return c;
  });

  const totalHeight = $derived(filtered.length * ROW_HEIGHT);
  const visibleStart = $derived(Math.max(0, Math.floor(viewTop / ROW_HEIGHT) - 6));
  const visibleEnd = $derived(Math.min(filtered.length, Math.ceil((viewTop + viewHeight) / ROW_HEIGHT) + 6));
  const visibleLines = $derived(filtered.slice(visibleStart, visibleEnd));

  const completion = $derived.by(() => {
    if (!ctx) {
      return null;
    }
    return buildCompletion(command, cursor, ctx.catalog, ctx.players, recent, {
      offline: !running,
      bridgeAvailable: ctx.bridge.available
    });
  });
  let bridgeSuggestions = $state<Suggestion[]>([]);
  let bridgeState = $state<'idle' | 'loading' | 'ok' | 'error'>('idle');
  let bridgeSeq = 0;
  let bridgeTimer: number | null = null;

  $effect(() => {
    // Enhanced completion: debounced, sequenced read-only bridge queries.
    // Late or failed responses never replace newer results and never block typing.
    const available = Boolean(ctx?.bridge.available);
    const text = command;
    const cur = cursor;
    const active = inputFocused && !dismissed;
    if (!available || !active || !text.trim()) {
      bridgeSeq++;
      bridgeSuggestions = [];
      bridgeState = 'idle';
      if (bridgeTimer) {
        window.clearTimeout(bridgeTimer);
        bridgeTimer = null;
      }
      return;
    }
    const seq = ++bridgeSeq;
    bridgeState = 'loading';
    if (bridgeTimer) window.clearTimeout(bridgeTimer);
    bridgeTimer = window.setTimeout(async () => {
      try {
        const res = await api<{ suggestions: { value: string; detail: string; source: string }[] }>(
          `/servers/${serverId}/console/suggest?line=${encodeURIComponent(text)}&cursor=${cur}`
        );
        if (seq !== bridgeSeq) return;
        bridgeSuggestions = res.suggestions.slice(0, 12).map((s) => ({
          value: s.value,
          label: s.value,
          detail: s.detail || 'Reported by Mallard Bridge',
          source: 'bridge',
          kind: 'value' as const,
          rank: 0,
          summary: 'Bridge suggestion'
        }));
        bridgeState = 'ok';
      } catch {
        if (seq !== bridgeSeq) return;
        bridgeSuggestions = [];
        bridgeState = 'error';
      }
    }, 80);
  });

  const suggestions = $derived.by(() => {
    const local = completion?.suggestions ?? [];
    if (!bridgeSuggestions.length) return local;
    const seen = new Set<string>();
    const merged: Suggestion[] = [];
    for (const item of [...bridgeSuggestions, ...local]) {
      const key = `${item.value.toLowerCase()}`;
      if (seen.has(key)) continue;
      seen.add(key);
      merged.push(item);
      if (merged.length >= 12) break;
    }
    return merged;
  });
  const popupOpen = $derived(inputFocused && !dismissed && suggestions.length > 0 && Boolean(ctx));
  const activeSuggestion = $derived(suggestions[Math.min(activeIndex, Math.max(0, suggestions.length - 1))]);
  const highlighted = $derived(
    completion?.command ? highlightLine(command, ctx!.catalog, completion.command.name) : highlightLine(command, ctx?.catalog ?? { version: null, assumed_version: true, edition: 'java', commands: [] })
  );
  const validation = $derived(completion?.validation ?? null);
  const hint = $derived(completion?.hint ?? '');
  const commandNameForHistory = $derived(splitCommand(command).name);

  function mapLine(text: string): LogLine {
    return { id: nextId++, text, level: parseLogLevel(text) };
  }

  function mergeLogs(incoming: string[]) {
    if (!incoming.length) return;
    const existingTexts = lines.slice(-300).map((l) => l.text);
    let overlap = 0;
    for (let k = Math.min(existingTexts.length, incoming.length); k > 0; k--) {
      let match = true;
      for (let i = 0; i < k; i++) {
        if (existingTexts[existingTexts.length - k + i] !== incoming[i]) {
          match = false;
          break;
        }
      }
      if (match) {
        overlap = k;
        break;
      }
    }
    const add = incoming.slice(overlap).map(mapLine);
    if (!add.length) return;
    appendLines(add);
  }

  async function appendLines(add: LogLine[]) {
    if (!add.length) return;
    const wasFollowing = !paused;
    let dropped = 0;
    const combined = [...lines, ...add];
    if (combined.length > maxLines) {
      dropped = combined.length - maxLines;
      lines = combined.slice(dropped);
    } else {
      lines = combined;
    }
    if (wasFollowing) {
      await tick();
      scrollToBottom();
    } else {
      newSincePaused += add.length;
      if (dropped > 0 && scrollEl) {
        scrollEl.scrollTop = Math.max(0, scrollEl.scrollTop - dropped * ROW_HEIGHT);
        updateViewport();
      }
    }
  }

  function scrollToBottom() {
    const el = scrollEl;
    if (!el) return;
    programmatic = true;
    el.scrollTop = el.scrollHeight;
    updateViewport();
    requestAnimationFrame(() => {
      programmatic = false;
    });
  }

  function updateViewport() {
    if (!scrollEl) return;
    viewTop = scrollEl.scrollTop;
    viewHeight = scrollEl.clientHeight;
  }

  function onScroll() {
    updateViewport();
    if (!scrollEl || programmatic) return;
    const atBottom = scrollEl.scrollHeight - scrollEl.scrollTop - scrollEl.clientHeight < 24;
    if (!paused && !atBottom) {
      paused = true;
    }
  }

  function jumpToLatest() {
    paused = false;
    newSincePaused = 0;
    tick().then(scrollToBottom);
  }

  function togglePause() {
    if (paused) jumpToLatest();
    else {
      paused = true;
    }
  }

  function applyFilter(next: typeof filter) {
    filter = next;
    newSincePaused = 0;
    tick().then(() => {
      if (!paused) scrollToBottom();
      else updateViewport();
    });
  }

  function applySearch() {
    tick().then(() => {
      if (!paused) scrollToBottom();
      else updateViewport();
    });
  }

  async function copyLogs() {
    const text = filtered.map((l) => l.text).join('\n');
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); } catch { /* ignore */ }
      ta.remove();
    }
    copied = true;
    toast(`Copied ${filtered.length} line${filtered.length === 1 ? '' : 's'}`, 'success');
    window.setTimeout(() => (copied = false), 1600);
  }

  async function loadContext(silent = false) {
    if (!silent) loading = true;
    try {
      const data = await api<ConsoleContext>(`/servers/${serverId}/console/context`);
      const initial = data.logs.lines.map(mapLine);
      if (!silent) {
        ctx = data;
        accessDenied = false;
        loadError = '';
        maxLines = data.limits.history_lines ?? 1000;
        lines = initial.slice(-maxLines);
        nextId = lines.length ? lines[lines.length - 1].id + 1 : 1;
        paused = false;
        newSincePaused = 0;
        tick().then(scrollToBottom);
      } else {
        ctx = data;
      }
      loadError = '';
    } catch (err) {
      if (!ctx) {
        const status = (err as { status?: number }).status;
        if (status === 403) accessDenied = true;
        else loadError = err instanceof Error ? err.message : 'Could not load console';
      }
    } finally {
      loading = false;
    }
  }

  function loadRecent() {
    try {
      const raw = localStorage.getItem(`mallard-recent-${serverId}`);
      recent = raw ? (JSON.parse(raw) as string[]).slice(0, 30) : [];
      const hist = sessionStorage.getItem(`mallard-history-${serverId}`);
      history = hist ? (JSON.parse(hist) as string[]).slice(0, 50) : [];
    } catch {
      recent = [];
      history = [];
    }
  }

  function saveRecent() {
    try {
      localStorage.setItem(`mallard-recent-${serverId}`, JSON.stringify(recent.slice(0, 30)));
    } catch { /* ignore */ }
  }

  function updateRecent(key: string, cmd: string) {
    if (SENSITIVE.has(cmd)) return;
    recent = [key, ...recent.filter((r) => r !== key)].slice(0, 30);
    saveRecent();
  }

  function recordHistory(text: string, cmdName: string) {
    if (SENSITIVE.has(cmdName)) return;
    history = [text, ...history.filter((h) => h !== text)].slice(0, 50);
    try {
      sessionStorage.setItem(`mallard-history-${serverId}`, JSON.stringify(history));
    } catch { /* ignore */ }
  }

  async function refreshStatus() {
    try {
      const data = await api<OverviewData>(`/servers/${serverId}/overview`);
      if (ctx) {
        ctx.stats = data.stats;
        ctx.players = data.stats.players;
        ctx.permissions = data.permissions;
        ctx.server = data.server;
        if (data.stats.version && data.stats.version !== ctx.catalog.version) {
          const fresh = await api<ConsoleContext>(`/servers/${serverId}/console/context`);
          ctx.catalog = fresh.catalog;
          ctx.bridge = fresh.bridge;
        }
      }
      onRefresh();
    } catch {
      // keep last known state; websocket will retry
    }
  }

  function scheduleStatusRefresh() {
    if (statusTimer) window.clearTimeout(statusTimer);
    statusTimer = window.setTimeout(() => {
      statusTimer = null;
      refreshStatus();
    }, 700);
  }

  async function resyncLogs() {
    try {
      const data = await api<{ lines: string[]; source: string | null }>(`/servers/${serverId}/console/logs?limit=200`);
      mergeLogs(data.lines);
    } catch {
      // ignore resync failure; live lines still flow
    }
  }

  function cleanupSocket() {
    if (pingTimer) {
      window.clearInterval(pingTimer);
      pingTimer = null;
    }
    if (reconnectTimer) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (countdownTimer) {
      window.clearInterval(countdownTimer);
      countdownTimer = null;
    }
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onclose = null;
      ws.onerror = null;
      try { ws.close(); } catch { /* ignore */ }
      ws = null;
    }
  }

  function scheduleReconnect() {
    if (disposed) return;
    reconnectAt = null;
    const delay = Math.min(15000, 900 * Math.pow(2, Math.min(reconnectAttempt, 4)));
    reconnectAttempt++;
    reconnectAt = Date.now() + delay;
    wsState = 'reconnecting';
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      reconnectAt = null;
      connectSocket();
    }, delay);
    if (countdownTimer) window.clearInterval(countdownTimer);
    countdownTimer = window.setInterval(() => {
      clockTick++;
      if (reconnectAt === null || Date.now() >= reconnectAt) {
        reconnectAt = null;
      }
    }, 250);
  }

  function connectSocket() {
    if (disposed || !canLive) return;
    cleanupSocket();
    if (countdownTimer) {
      window.clearInterval(countdownTimer);
      countdownTimer = null;
    }
    wsState = hadConnected ? 'reconnecting' : 'connecting';
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const url = `${proto}//${window.location.host}/ws/mallard?server_id=${encodeURIComponent(serverId)}`;
    let socket: WebSocket;
    try {
      socket = new WebSocket(url);
    } catch {
      scheduleReconnect();
      return;
    }
    ws = socket;
    socket.onopen = () => {
      if (disposed || ws !== socket) return;
      wsState = 'connected';
      reconnectAttempt = 0;
      reconnectAt = null;
      if (countdownTimer) {
        window.clearInterval(countdownTimer);
        countdownTimer = null;
      }
      if (pingTimer) window.clearInterval(pingTimer);
      pingTimer = window.setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ event: 'ping' }));
        }
      }, 20000);
      const wasReconnect = hadConnected;
      hadConnected = true;
      if (wasReconnect) resyncLogs();
    };
    socket.onmessage = (event) => {
      if (disposed || ws !== socket) return;
      try {
        const message = JSON.parse(event.data) as { event: string; data?: { lines?: string[] } };
        if (message.event === 'log' && message.data?.lines) {
          appendLines(message.data.lines.map(mapLine));
        } else if (message.event === 'status_changed') {
          scheduleStatusRefresh();
        } else if (message.event === 'ready') {
          scheduleStatusRefresh();
        } else if (message.event === 'permissions_changed') {
          // Role/permission change invalidated this live stream: stop using
          // stale context, refresh account permissions and reconnect only if
          // the backend still authorizes the current role.
          wsState = 'denied';
          cleanupSocket();
          ctx = null;
          bridgeSuggestions = [];
          bridgeState = 'idle';
          void Promise.resolve(onRefresh()).then(() => loadContext());
        }
      } catch {
        // ignore malformed frame
      }
    };
    socket.onerror = () => {
      // onclose handles reconnect
    };
    socket.onclose = (event) => {
      if (disposed || ws !== socket) return;
      ws = null;
      if (pingTimer) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
      if (event.code === 1008) {
        wsState = 'denied';
        return;
      }
      scheduleReconnect();
    };
  }

  function reconnectNow() {
    if (reconnectTimer) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    reconnectAttempt = 0;
    connectSocket();
  }

  async function onInput() {
    dismissed = false;
    activeIndex = 0;
    cursor = inputEl?.selectionStart ?? command.length;
    sendError = '';
    syncScroll();
  }

  function syncCursor() {
    cursor = inputEl?.selectionStart ?? command.length;
  }

  function syncScroll() {
    if (highlightInner && inputEl) {
      highlightInner.style.transform = `translateX(${-inputEl.scrollLeft}px)`;
    }
  }

  async function accept(suggestion: Suggestion | undefined) {
    if (!suggestion || !completion || !ctx) return;
    const res = applySuggestion(command, cursor, completion, suggestion);
    const commandName = completion.command?.name ?? (completion.tokenIndex === 0 ? suggestion.value : '');
    if (completion.tokenIndex === 0) {
      updateRecent(suggestion.value, suggestion.value);
    } else if (commandName) {
      const argIdx = completion.tokenIndex - 1;
      updateRecent(`${commandName}:${argIdx}:${suggestion.value}`, commandName);
    }
    command = res.line;
    cursor = res.cursor;
    activeIndex = 0;
    dismissed = false;
    await tick();
    if (inputEl) {
      inputEl.focus();
      inputEl.setSelectionRange(res.cursor, res.cursor);
      syncScroll();
    }
  }

  function moveSuggestion(delta: number) {
    if (!suggestions.length) return;
    activeIndex = (Math.min(activeIndex, suggestions.length - 1) + delta + suggestions.length) % suggestions.length;
    tick().then(() => {
      const el = document.querySelector<HTMLElement>(`[data-suggestion="${activeIndex}"]`);
      el?.scrollIntoView({ block: 'nearest' });
    });
  }

  function navigateHistory(delta: number) {
    if (!history.length) return;
    if (historyIndex === -1 && delta > 0) {
      historyDraft = command;
      historyIndex = 0;
    } else if (delta > 0) {
      historyIndex = Math.min(history.length - 1, historyIndex + 1);
    } else if (delta < 0) {
      historyIndex -= 1;
      if (historyIndex < 0) {
        historyIndex = -1;
        command = historyDraft;
        cursor = command.length;
        tick().then(() => inputEl?.setSelectionRange(cursor, cursor));
        return;
      }
    } else {
      return;
    }
    command = history[historyIndex] ?? command;
    cursor = command.length;
    dismissed = true;
    tick().then(() => {
      inputEl?.setSelectionRange(command.length, command.length);
      syncScroll();
    });
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Tab') {
      if (popupOpen && activeSuggestion) {
        e.preventDefault();
        accept(activeSuggestion);
      }
      return;
    }
    if (e.key === 'Enter') {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        submit();
        return;
      }
      e.preventDefault();
      if (popupOpen && activeSuggestion) {
        accept(activeSuggestion);
      }
      return;
    }
    if (e.key === 'ArrowDown') {
      if (popupOpen) {
        e.preventDefault();
        moveSuggestion(1);
      } else {
        e.preventDefault();
        navigateHistory(-1);
      }
      return;
    }
    if (e.key === 'ArrowUp') {
      if (popupOpen) {
        e.preventDefault();
        moveSuggestion(-1);
      } else {
        e.preventDefault();
        navigateHistory(1);
      }
      return;
    }
    if (e.key === 'Escape') {
      if (popupOpen) {
        e.preventDefault();
        dismissed = true;
      }
      return;
    }
  }

  async function submit() {
    if (!ctx || sending) return;
    if (!canCommand) {
      sendError = 'Your role does not have the Commands permission for this server.';
      return;
    }
    if (!running) {
      sendError = 'Server is offline. The command was not sent.';
      return;
    }
    if (!liveReady) {
      sendError = 'Live console is disconnected. Reconnect before sending commands.';
      return;
    }
    const text = command.trim();
    if (!text) return;
    if (text.length > 512) {
      sendError = 'Commands are limited to 512 characters.';
      return;
    }
    sending = true;
    sendError = '';
    try {
      await api(`/servers/${serverId}/console/execute`, {
        method: 'POST',
        body: JSON.stringify({ command: text })
      });
      const cmdName = splitCommand(text).name;
      recordHistory(text, cmdName);
      command = '';
      cursor = 0;
      historyIndex = -1;
      dismissed = false;
      activeIndex = 0;
      toast('Command sent', 'success');
      await tick();
      inputEl?.focus();
      syncScroll();
    } catch (err) {
      sendError = err instanceof Error ? err.message : 'Command was not accepted';
      if (err instanceof Error && /offline/i.test(err.message)) {
        scheduleStatusRefresh();
      }
    } finally {
      sending = false;
    }
  }

  function focusInput() {
    inputEl?.focus();
  }

  onMount(() => {
    disposed = false;
    window.addEventListener('mallard-server-changed', onServerChanged);
    const id = window.setInterval(() => {
      if (wsState === 'reconnecting') clockTick++;
    }, 500);
    return () => {
      disposed = true;
      cleanupSocket();
      if (statusTimer) window.clearTimeout(statusTimer);
      resizeObserver?.disconnect();
      window.removeEventListener('mallard-server-changed', onServerChanged);
      window.clearInterval(id);
    };
  });

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) scheduleStatusRefresh();
  }

  let activeServerId = '';
  $effect(() => {
    if (serverId && serverId !== activeServerId) {
      activeServerId = serverId;
      disposed = false;
      hadConnected = false;
      cleanupSocket();
      wsState = 'offline';
      reconnectAttempt = 0;
      ctx = null;
      lines = [];
      command = '';
      sendError = '';
      paused = false;
      newSincePaused = 0;
      loadRecent();
      loadContext();
    }
  });

  $effect(() => {
    // Connect once the context confirms live permission for the active server.
    if (ctx && ctx.server.id === serverId && ctx.permissions.terminal && wsState === 'offline' && !ws) {
      connectSocket();
    }
  });

  $effect(() => {
    const el = scrollEl;
    if (resizeObserver) {
      resizeObserver.disconnect();
      resizeObserver = null;
    }
    if (el) {
      resizeObserver = new ResizeObserver(() => {
        updateViewport();
        if (!paused) scrollToBottom();
      });
      resizeObserver.observe(el);
      updateViewport();
    }
  });

  $effect(() => {
    // Clamp active suggestion index when the suggestion list changes.
    if (activeIndex >= suggestions.length) activeIndex = 0;
  });

  const streamLabel = $derived.by(() => {
    if (!ctx) return 'Loading';
    if (!canLive) return 'Snapshot';
    if (wsState === 'connected') return 'Live';
    if (wsState === 'connecting') return 'Connecting';
    if (wsState === 'reconnecting') {
      const secs = reconnectAt ? Math.max(0, Math.ceil((reconnectAt - Date.now()) / 1000)) : null;
      return secs !== null ? `Reconnecting in ${secs}s` : 'Reconnecting';
    }
    if (wsState === 'denied') return 'Stream denied';
    return 'Disconnected';
  });

  const emptyLogMessage = $derived.by(() => {
    if (!ctx) return 'Loading console…';
    if (!canViewLogs) return 'Your role cannot view logs for this server.';
    if (lines.length === 0) {
      return running
        ? 'No console output has been captured yet. New lines from the server will appear here live.'
        : 'The server has not produced any console output. Start it from Overview to see live logs here.';
    }
    if (!filtered.length) return 'No log lines match the current filter.';
    return '';
  });

  const countdownText = $derived.by(() => {
    clockTick;
    if (wsState !== 'reconnecting' || !reconnectAt) return '';
    return `${Math.max(0, Math.ceil((reconnectAt - Date.now()) / 1000))}s`;
  });
</script>

<svelte:head><title>{ctx?.server.name ?? server?.name ?? 'Server'} · Console · Mallard</title></svelte:head>

<div class="console-page">
  {#if loading && !ctx}
    <div class="loading-state"><LoaderCircle size={18} class="spin" /> Loading console context…</div>
  {:else if accessDenied}
    <div class="access-state">
      <LockKeyhole size={22} />
      <h2>Console access restricted</h2>
      <p>Your account does not have the Logs or Terminal permission on this server. Ask an administrator to update your Crafty role.</p>
      <a class="btn" href={`/mallard/servers/${serverId}/overview`}>Back to Overview</a>
    </div>
  {:else if loadError && !ctx}
    <div class="access-state">
      <AlertTriangle size={22} />
      <h2>Console unavailable</h2>
      <p>{loadError}</p>
      <button class="btn" onclick={() => loadContext()}>Try again</button>
    </div>
  {:else if ctx}
    <header class="console-head">
      <div class="head-title">
        <h1>Console</h1>
        <span class="pill" class:pill-ok={running} class:pill-warn={!running}>
          <CircleDot size={12} /> {running ? 'Server online' : 'Server offline'}
        </span>
        <span
          class="pill stream-pill"
          class:pill-ok={wsState === 'connected'}
          class:pill-warn={wsState === 'reconnecting' || wsState === 'connecting'}
          class:pill-danger={wsState === 'denied'}
          title={wsState === 'reconnecting' ? `Disconnected — retrying in ${countdownText}` : undefined}
        >
          {#if wsState === 'connected'}<Wifi size={12} />{:else if wsState === 'reconnecting' || wsState === 'connecting'}<RefreshCw size={12} class="spin" />{:else}<WifiOff size={12} />{/if}
          {streamLabel}{#if wsState === 'reconnecting' && countdownText} · {countdownText}{/if}
        </span>
        {#if !canCommand}
          <span class="pill pill-warn"><LockKeyhole size={12} /> Read-only</span>
        {/if}
      </div>
      <div class="head-meta">
        <span class="meta-item"><strong>{ctx.server.name}</strong></span>
        {#if ctx.stats.version}<span class="meta-item">{ctx.stats.version}</span>{/if}
        <span class="meta-item mono">{lines.length}/{maxLines} lines retained</span>
      </div>
    </header>

    {#if wsState === 'reconnecting' || wsState === 'connecting'}
      <div class="stream-banner warn" role="status">
        <RefreshCw size={14} class="spin" />
        <span>
          {wsState === 'connecting' ? 'Connecting to the live console stream…' : `Live stream disconnected. Reconnecting in ${countdownText || 'a moment'} — command submission is paused until the stream returns.`}
        </span>
        <button class="btn small" onclick={reconnectNow}>Reconnect now</button>
      </div>
    {:else if wsState === 'denied'}
      <div class="stream-banner danger" role="alert">
        <LockKeyhole size={14} />
        <span>The live stream was refused for this account. Log file access and command permissions are enforced by the backend.</span>
      </div>
    {:else if !canLive}
      <div class="stream-banner info" role="status">
        <Info size={14} />
        <span>{canViewLogs ? 'Snapshot view: your role can read the log file but not the live Terminal stream.' : 'Console access is restricted for this role.'}{#if ctx.logs.truncated} Showing the bounded tail of the log file.{/if}</span>
      </div>
    {/if}

    <div class="console-toolbar">
      <div class="search-box">
        <Search size={13} />
        <input
          type="search"
          placeholder="Filter visible lines…"
          bind:value={search}
          oninput={applySearch}
          aria-label="Filter console lines"
          spellcheck="false"
        />
        {#if search}
          <button class="clear-search" onclick={() => { search = ''; applySearch(); }} aria-label="Clear search"><X size={12} /></button>
        {/if}
      </div>
      <div class="filter-group" role="group" aria-label="Severity filter">
        <span class="filter-label"><Filter size={12} /></span>
        <button class="filter-chip" class:active={filter === 'all'} onclick={() => applyFilter('all')}>All <span>{counts.all}</span></button>
        <button class="filter-chip info" class:active={filter === 'info'} onclick={() => applyFilter('info')}>Info <span>{counts.info}</span></button>
        <button class="filter-chip warn" class:active={filter === 'warn'} onclick={() => applyFilter('warn')}>Warn <span>{counts.warn}</span></button>
        <button class="filter-chip error" class:active={filter === 'error'} onclick={() => applyFilter('error')}>Error <span>{counts.error}</span></button>
      </div>
      <div class="toolbar-actions">
        <button class="btn small" class:active-toggle={paused} onclick={togglePause} title={paused ? 'Resume auto-scroll' : 'Pause scrolling'}>
          {#if paused}<Play size={12} /> Resume{:else}<Pause size={12} /> Pause{/if}
        </button>
        <button class="btn small" onclick={copyLogs} disabled={!filtered.length}>
          {#if copied}<Check size={12} /> Copied{:else}<Clipboard size={12} /> Copy{/if}
        </button>
      </div>
    </div>

    <div class="log-area">
      {#if emptyLogMessage}
        <div class="log-empty">
          {#if !canViewLogs}<LockKeyhole size={20} />{:else}<TerminalSquare size={20} />{/if}
          <p>{emptyLogMessage}</p>
          {#if ctx.logs.source === 'log-file' && lines.length > 0}
            <span class="empty-sub">Source: Crafty log file tail · bounded history</span>
          {/if}
        </div>
      {:else}
        <div
          class="log-scroll scroll-thin"
          bind:this={scrollEl}
          onscroll={onScroll}
          tabindex="0"
          aria-label="Server console output"
        >
          <div class="log-spacer" style={`height:${totalHeight}px`}>
            {#each visibleLines as line, i (line.id)}
              {@const idx = visibleStart + i}
              <div
                class="log-row level-{line.level}"
                style={`transform: translateY(${idx * ROW_HEIGHT}px); height:${ROW_HEIGHT}px`}
                data-level={line.level}
              >
                <span class="line-no tabular">{idx + 1}</span>
                <span class="line-text mono">{line.text}</span>
              </div>
            {/each}
          </div>
        </div>
        {#if paused}
          <button class="jump-latest" class:has-new={newSincePaused > 0} onclick={jumpToLatest}>
            <ArrowDown size={13} />
            {newSincePaused > 0 ? `${newSincePaused} new line${newSincePaused === 1 ? '' : 's'}` : 'Jump to latest'}
          </button>
        {/if}
      {/if}
    </div>

    <section class="composer" aria-label="Command input">
      <div class="composer-meta">
        <span class="composer-label"><TerminalSquare size={13} /> Command input</span>
        <span class="index-badge" title={ctx.bridge.reason}>
          <PlugZap size={12} />
          {#if catalogKnown}Local index · {ctx.server.version}{:else}Local index · generic Java (version unavailable){/if}
        </span>
        <span class="source-badge" class:warn={!ctx.bridge.available} class:ok={ctx.bridge.available} title={ctx.bridge.reason}>
          {#if usingLocalBridge}Basic mode · {ctx.bridge.reason}{:else}Enhanced mode · Mallard Bridge{/if}
        </span>
        {#if ctx.bridge.available && bridgeState === 'loading'}
          <span class="source-badge">Querying bridge…</span>
        {:else if ctx.bridge.available && bridgeState === 'error'}
          <span class="source-badge warn">Bridge timeout · local index still active</span>
        {/if}
        {#if ctx.stats.stale}<span class="pill pill-warn">Ping sample stale</span>{/if}
        <span class="composer-spacer"></span>
        {#if ctx.stats.sampled_at}
          <span class="players-sampled"><Users size={12} /> {ctx.players.length ? `${ctx.players.length} player${ctx.players.length === 1 ? '' : 's'} in sample` : 'No player names in sample'}</span>
        {/if}
      </div>

      {#if !canCommand}
        <div class="readonly-banner">
          <LockKeyhole size={14} />
          <span>Read-only console: your role does not have the Commands permission on this server. The backend rejects command execution for this account.</span>
        </div>
      {:else if !running}
        <div class="readonly-banner warn">
          <WifiOff size={14} />
          <span>Server is offline. Command submission is disabled until the server starts; suggestions remain available for reference.</span>
        </div>
      {:else if !liveReady && canLive}
        <div class="readonly-banner warn">
          <RefreshCw size={14} class="spin" />
          <span>Live stream is not connected. Command submission is disabled to avoid acting on stale state.</span>
        </div>
      {/if}

      <div class="input-row">
        <div class="command-field" class:focused={inputFocused} class:disabled={!canCommand || !running || !liveReady}>
          <div class="highlight-layer" aria-hidden="true">
            <span class="highlight-inner" bind:this={highlightInner}>
              {#each highlighted as seg, i (i)}<span class={seg.cls}>{seg.text}</span>{/each}
            </span>
          </div>
          <input
            bind:this={inputEl}
            class="cmd-input mono"
            type="text"
            bind:value={command}
            oninput={onInput}
            onkeydown={onKeydown}
            onkeyup={syncCursor}
            onclick={syncCursor}
            onfocus={() => { inputFocused = true; dismissed = false; syncCursor(); }}
            onblur={() => { setTimeout(() => (inputFocused = false), 120); }}
            onscroll={syncScroll}
            maxlength="512"
            placeholder={canCommand ? (running ? 'Type a command, e.g. list or gamemode creative …' : 'Server offline — start it from Overview') : 'Commands permission required'}
            disabled={!canCommand}
            autocomplete="off"
            autocapitalize="off"
            autocorrect="off"
            spellcheck="false"
            aria-label="Server command"
            aria-autocomplete="list"
            aria-expanded={popupOpen}
            aria-controls="command-suggestions"
            role="combobox"
          />
          {#if popupOpen && suggestions.length}
            <div id="command-suggestions" class="suggest-popup animate-pop" role="listbox" aria-label="Command suggestions">
              <div class="suggest-head">
                <span>Suggestions</span>
                <span class="suggest-source">{hint || 'local index'}</span>
              </div>
              <div class="suggest-list scroll-thin">
                {#each suggestions as sug, i (sug.value)}
                  {@const active = i === Math.min(activeIndex, suggestions.length - 1)}
                  <button
                    type="button"
                    class="suggest-row"
                    class:active
                    data-suggestion={i}
                    role="option"
                    aria-selected={active}
                    onmousedown={(e) => { e.preventDefault(); accept(sug); }}
                    onmouseenter={() => (activeIndex = i)}
                  >
                    <span class="suggest-icon">
                      {#if sug.kind === 'command'}<TerminalSquare size={13} />{:else if sug.source === 'selector'}<Users size={13} />{:else}<Hash size={13} />{/if}
                    </span>
                    <span class="suggest-copy">
                      <span class="suggest-main">
                        <span class="suggest-label mono">{sug.label}</span>
                        <span class="suggest-detail">{sug.kind === 'command' ? sug.detail : sug.summary ?? ''}</span>
                      </span>
                      <span class="suggest-sub">{sug.kind === 'command' ? sug.summary : sug.detail}</span>
                    </span>
                    <span class="suggest-origin">{sug.kind === 'value' && sug.source === 'local-index' ? 'local' : sug.source}</span>
                  </button>
                {/each}
              </div>
              {#if activeSuggestion}
                <div class="suggest-foot">
                  <span class="foot-arg">
                    <strong>{completion?.command?.syntax ?? activeSuggestion.label}</strong>
                    <span>{activeSuggestion.summary ?? activeSuggestion.detail}</span>
                  </span>
                  <span class="foot-keys"><span class="kbd">↑↓</span><span class="kbd">Tab</span><span class="kbd">↵</span> accept</span>
                </div>
              {/if}
            </div>
          {/if}
        </div>
        <button
          class="send-btn"
          onclick={submit}
          disabled={!canSend}
          title="Send command (Ctrl/Cmd+Enter)"
          aria-label="Send command"
        >
          {#if sending}<LoaderCircle size={14} class="spin" />{:else}<Send size={14} />{/if}
          <span>Send</span>
        </button>
      </div>

      <div class="composer-hint">
        <div class="hint-left">
          {#if sendError}
            <span class="hint-line error" role="alert"><AlertTriangle size={12} /> {sendError}</span>
          {:else if validation}
            <span class="hint-line" class:warn={validation.level === 'warn'} class:info={validation.level === 'info'}>
              <Info size={12} /> {validation.text}
            </span>
          {:else if hint}
            <span class="hint-line"><CornerDownLeft size={12} /> {hint}</span>
          {:else}
            <span class="hint-line"><Info size={12} /> Free typing is allowed for plugin and unknown commands; nothing is executed to discover suggestions.</span>
          {/if}
        </div>
        <div class="hint-right">
          <span class="shortcut-hint"><span class="kbd">Tab</span> accept</span>
          <span class="shortcut-hint"><span class="kbd">↑↓</span> history</span>
          <span class="shortcut-hint"><span class="kbd">{navigator.platform.includes('Mac') ? '⌘' : 'Ctrl'}+↵</span> send</span>
          <span class="char-count tabular" class:over={command.length > 480}>{command.length}/512</span>
        </div>
      </div>
    </section>
  {/if}
</div>

<style>
  .console-page {
    height: 100%;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--bg);
  }
  .loading-state {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 40px 24px;
    color: var(--muted);
    font-size: 13px;
  }
  .access-state {
    margin: auto;
    max-width: 420px;
    padding: 24px;
    display: grid;
    justify-items: center;
    text-align: center;
    gap: 8px;
    color: var(--muted);
  }
  .access-state :global(svg) {
    color: var(--faint);
  }
  .access-state h2 {
    margin: 4px 0 0;
    color: var(--text);
    font-size: 16px;
    font-weight: 620;
  }
  .access-state p {
    margin: 0 0 8px;
    font-size: 13px;
    line-height: 1.55;
  }
  .console-head {
    flex: none;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 18px;
    border-bottom: 1px solid var(--border);
    background: var(--bg);
  }
  .head-title {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 7px;
    min-width: 0;
  }
  h1 {
    margin: 0 4px 0 0;
    font-size: 17px;
    font-weight: 630;
    letter-spacing: -0.025em;
  }
  .head-meta {
    display: flex;
    align-items: center;
    gap: 12px;
    color: var(--muted);
    font-size: 11px;
    white-space: nowrap;
  }
  .meta-item strong {
    color: var(--text-soft);
    font-weight: 560;
  }
  .stream-banner {
    flex: none;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 7px 18px;
    font-size: 12px;
    border-bottom: 1px solid var(--border);
  }
  .stream-banner.warn {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .stream-banner.danger {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .stream-banner.info {
    background: var(--info-soft);
    color: var(--info);
  }
  .stream-banner .btn {
    margin-left: auto;
    height: 24px;
    font-size: 11px;
    background: var(--surface);
  }
  .console-toolbar {
    flex: none;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 18px;
    border-bottom: 1px solid var(--border);
    background: var(--bg-elevated);
  }
  .search-box {
    position: relative;
    display: flex;
    align-items: center;
    width: 210px;
    flex: none;
  }
  .search-box :global(svg) {
    position: absolute;
    left: 9px;
    color: var(--faint);
    pointer-events: none;
  }
  .search-box input {
    width: 100%;
    height: 28px;
    padding: 0 26px 0 27px;
    font-size: 12px;
    background: var(--bg);
  }
  .clear-search {
    position: absolute;
    right: 4px;
    width: 20px;
    height: 20px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border: none;
    background: transparent;
    color: var(--muted);
    border-radius: 4px;
  }
  .clear-search:hover {
    background: var(--surface-hover);
    color: var(--text);
  }
  .filter-group {
    display: flex;
    align-items: center;
    gap: 2px;
    min-width: 0;
  }
  .filter-label {
    display: inline-flex;
    align-items: center;
    color: var(--faint);
    margin-right: 3px;
  }
  .filter-chip {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    height: 26px;
    padding: 0 8px;
    border: 1px solid transparent;
    border-radius: 6px;
    background: transparent;
    color: var(--muted);
    font-size: 11.5px;
    font-weight: 550;
    white-space: nowrap;
  }
  .filter-chip span {
    color: var(--faint);
    font-size: 10px;
    font-variant-numeric: tabular-nums;
  }
  .filter-chip:hover {
    background: var(--surface-hover);
    color: var(--text);
  }
  .filter-chip.active {
    background: var(--surface-active);
    border-color: var(--border-strong);
    color: var(--text);
  }
  .filter-chip.warn.active {
    color: var(--warn);
  }
  .filter-chip.error.active {
    color: var(--danger);
  }
  .toolbar-actions {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 6px;
    flex: none;
  }
  .btn.small {
    height: 27px;
    padding: 0 8px;
    font-size: 11.5px;
  }
  .btn.active-toggle {
    border-color: var(--warn);
    color: var(--warn);
    background: var(--warn-soft);
  }
  .log-area {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--bg-elevated);
  }
  .log-scroll {
    flex: 1;
    min-height: 0;
    overflow: auto;
    position: relative;
    outline: none;
    background:
      linear-gradient(90deg, transparent 0, transparent 54px, var(--border) 54px, var(--border) 55px, transparent 55px);
  }
  .log-scroll:focus-visible {
    box-shadow: inset 0 0 0 1px var(--accent);
  }
  .log-spacer {
    position: relative;
    width: 100%;
    min-width: max-content;
  }
  .log-row {
    position: absolute;
    left: 0;
    top: 0;
    display: flex;
    align-items: center;
    width: max-content;
    min-width: 100%;
    font-size: 12px;
    line-height: 22px;
    color: var(--log-info);
    white-space: pre;
  }
  .log-row:hover {
    background: color-mix(in srgb, var(--surface-hover) 55%, transparent);
  }
  .line-no {
    width: 54px;
    flex: none;
    padding-right: 10px;
    text-align: right;
    color: var(--faint);
    font-size: 10px;
    user-select: none;
    position: sticky;
    left: 0;
    background: var(--bg-elevated);
  }
  .log-row:hover .line-no {
    background: var(--surface-hover);
  }
  .line-text {
    padding: 0 16px 0 10px;
    white-space: pre;
    user-select: text;
  }
  .log-row.level-warn {
    color: var(--log-warn);
  }
  .log-row.level-error {
    color: var(--log-error);
  }
  .log-row.level-debug {
    color: var(--log-debug);
  }
  .log-row.level-error .line-no {
    box-shadow: inset 2px 0 0 var(--danger);
  }
  .log-row.level-warn .line-no {
    box-shadow: inset 2px 0 0 var(--warn);
  }
  .log-empty {
    flex: 1;
    display: grid;
    align-content: center;
    justify-items: center;
    gap: 8px;
    padding: 30px;
    text-align: center;
    color: var(--muted);
  }
  .log-empty :global(svg) {
    color: var(--faint);
  }
  .log-empty p {
    margin: 0;
    max-width: 430px;
    font-size: 12.5px;
    line-height: 1.55;
  }
  .empty-sub {
    color: var(--faint);
    font-size: 11px;
  }
  .jump-latest {
    position: absolute;
    right: 18px;
    bottom: 12px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    background: var(--surface);
    color: var(--text-soft);
    font-size: 11.5px;
    font-weight: 570;
    box-shadow: var(--shadow);
    z-index: 4;
  }
  .jump-latest.has-new {
    border-color: var(--accent-border);
    color: var(--accent-bright);
    background: var(--surface);
  }
  .composer {
    flex: none;
    padding: 9px 18px 8px;
    border-top: 1px solid var(--border);
    background: var(--surface);
    position: relative;
    z-index: 10;
  }
  .composer-meta {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 8px;
    font-size: 10.5px;
    color: var(--muted);
  }
  .composer-label {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text-soft);
    font-size: 11.5px;
    font-weight: 600;
  }
  .index-badge,
  .source-badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    height: 20px;
    padding: 0 6px;
    border: 1px solid var(--border);
    border-radius: 5px;
    background: var(--bg-elevated);
    color: var(--muted);
    font-size: 10.5px;
    white-space: nowrap;
  }
  .source-badge.warn {
    color: var(--warn);
    border-color: color-mix(in srgb, var(--warn) 30%, var(--border));
    background: var(--warn-soft);
  }
  .source-badge.ok {
    color: var(--accent-bright);
    border-color: var(--accent-border);
    background: var(--accent-soft);
  }
  .composer-spacer {
    flex: 1;
  }
  .players-sampled {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
  }
  .readonly-banner {
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 6px 9px;
    margin-bottom: 8px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg-elevated);
    color: var(--muted);
    font-size: 11.5px;
    line-height: 1.4;
  }
  .readonly-banner.warn {
    border-color: color-mix(in srgb, var(--warn) 30%, var(--border));
    background: var(--warn-soft);
    color: var(--warn);
  }
  .input-row {
    display: flex;
    align-items: stretch;
    gap: 7px;
    position: relative;
  }
  .command-field {
    position: relative;
    flex: 1;
    min-width: 0;
    height: 38px;
    border: 1px solid var(--border-strong);
    border-radius: 8px;
    background: var(--bg-elevated);
    overflow: visible;
    transition: border-color 120ms ease, box-shadow 120ms ease;
  }
  .command-field.focused {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .command-field.disabled {
    opacity: 0.65;
  }
  .highlight-layer {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    padding: 0 11px;
    overflow: hidden;
    pointer-events: none;
    border-radius: 7px;
  }
  .highlight-inner {
    white-space: pre;
    font-family: var(--font-mono);
    font-size: 13px;
    line-height: 1;
    display: inline-block;
    will-change: transform;
  }
  .cmd-input {
    position: relative;
    z-index: 2;
    width: 100%;
    height: 36px;
    padding: 0 11px;
    border: none !important;
    box-shadow: none !important;
    background: transparent !important;
    color: transparent !important;
    caret-color: var(--text);
    font-family: var(--font-mono);
    font-size: 13px;
    line-height: 36px;
  }
  .cmd-input::placeholder {
    color: var(--faint);
    opacity: 1;
  }
  .cmd-input::selection {
    background: color-mix(in srgb, var(--accent) 34%, transparent);
    color: transparent;
  }
  .send-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    height: 38px;
    padding: 0 15px;
    border: 1px solid var(--accent);
    border-radius: 8px;
    background: var(--accent);
    color: var(--accent-contrast);
    font-size: 12.5px;
    font-weight: 620;
    flex: none;
    transition: background 120ms ease, opacity 120ms ease;
  }
  .send-btn:hover:not(:disabled) {
    background: var(--accent-bright);
    border-color: var(--accent-bright);
  }
  .send-btn:disabled {
    opacity: 0.42;
  }
  .suggest-popup {
    position: absolute;
    left: 0;
    right: 0;
    bottom: calc(100% + 7px);
    z-index: 30;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: 10px;
    box-shadow: var(--shadow);
    overflow: hidden;
    max-width: 720px;
  }
  .suggest-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 6px 10px;
    border-bottom: 1px solid var(--border);
    background: var(--bg-elevated);
    color: var(--faint);
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: 0.05em;
    text-transform: uppercase;
  }
  .suggest-source {
    color: var(--muted);
    font-weight: 500;
    letter-spacing: 0;
    text-transform: none;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .suggest-list {
    max-height: 236px;
    overflow-y: auto;
    padding: 4px;
  }
  .suggest-row {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 5px 7px;
    border: none;
    border-radius: 6px;
    background: transparent;
    text-align: left;
    color: var(--text-soft);
  }
  .suggest-row.active {
    background: var(--accent-soft);
    color: var(--text);
  }
  .suggest-icon {
    width: 22px;
    height: 22px;
    flex: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: var(--bg-elevated);
    color: var(--muted);
  }
  .suggest-row.active .suggest-icon {
    color: var(--accent-bright);
    border-color: var(--accent-border);
  }
  .suggest-copy {
    flex: 1;
    min-width: 0;
    display: grid;
    gap: 1px;
  }
  .suggest-main {
    display: flex;
    align-items: baseline;
    gap: 8px;
    min-width: 0;
  }
  .suggest-label {
    font-size: 12px;
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
  }
  .suggest-detail {
    color: var(--muted);
    font-size: 11px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .suggest-sub {
    color: var(--faint);
    font-size: 10.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .suggest-origin {
    flex: none;
    padding: 1px 5px;
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--muted);
    font-size: 9.5px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }
  .suggest-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 7px 10px;
    border-top: 1px solid var(--border);
    background: var(--bg-elevated);
    font-size: 11px;
  }
  .foot-arg {
    min-width: 0;
    display: flex;
    align-items: baseline;
    gap: 8px;
    color: var(--muted);
    overflow: hidden;
  }
  .foot-arg strong {
    color: var(--text-soft);
    font-family: var(--font-mono);
    font-weight: 500;
    font-size: 11px;
    white-space: nowrap;
  }
  .foot-arg span {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .foot-keys {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    color: var(--faint);
    white-space: nowrap;
    flex: none;
  }
  .composer-hint {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-top: 7px;
    font-size: 11px;
    color: var(--muted);
    min-height: 18px;
  }
  .hint-left {
    min-width: 0;
    flex: 1;
  }
  .hint-line {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 100%;
  }
  .hint-line.warn {
    color: var(--warn);
  }
  .hint-line.info {
    color: var(--muted);
  }
  .hint-line.error {
    color: var(--danger);
  }
  .hint-right {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: none;
    color: var(--faint);
    font-size: 10.5px;
  }
  .shortcut-hint {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
  }
  .char-count {
    color: var(--faint);
    min-width: 44px;
    text-align: right;
  }
  .char-count.over {
    color: var(--danger);
  }
  .spin {
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
  @media (max-width: 900px) {
    .head-meta {
      display: none;
    }
    .console-toolbar {
      flex-wrap: wrap;
      padding: 7px 12px;
      gap: 6px;
    }
    .search-box {
      width: 100%;
      order: 1;
    }
    .filter-group {
      order: 2;
      overflow-x: auto;
      max-width: 100%;
      scrollbar-width: none;
    }
    .toolbar-actions {
      order: 3;
    }
    .composer {
      padding: 8px 12px calc(8px + env(safe-area-inset-bottom));
    }
    .composer-meta .source-badge,
    .players-sampled {
      display: none;
    }
    .hint-right .shortcut-hint {
      display: none;
    }
    .console-head {
      padding: 10px 12px;
    }
    .stream-banner {
      padding: 7px 12px;
    }
  }
  @media (max-width: 640px) {
    .line-no {
      display: none;
    }
    .log-scroll {
      background: none;
    }
    .line-text {
      padding-left: 12px;
    }
    .log-row {
      font-size: 11px;
    }
    .hint-left .hint-line {
      white-space: normal;
    }
    .send-btn {
      padding: 0 12px;
    }
    .suggest-popup {
      position: fixed;
      left: 8px;
      right: 8px;
      bottom: 132px;
      max-width: none;
    }
    .toolbar-actions .btn span {
      display: none;
    }
  }
</style>
