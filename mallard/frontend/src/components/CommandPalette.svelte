<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import {
    Activity,
    Archive,
    ArrowRight,
    CalendarClock,
    ScrollText,
    Command,
    Cpu,
    FolderOpen,
    Gauge,
    Info,
    LogOut,
    Moon,
    Package,
    Play,
    Plus,
    RefreshCw,
    RotateCcw,
    Search,
    Server,
    Settings as SettingsIcon,
    Square,
    Sun,
    TerminalSquare,
    UserRound,
    Users,
    Webhook
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { themeState, toggleTheme } from '../lib/theme.svelte';
  import { toast, ui, requestConfirm } from '../lib/ui.svelte';
  import type { BackupsData, MeData, OverviewData, ServerRow } from '../lib/types';

  let {
    me,
    activeServer,
    onLogout,
    onRefresh
  }: {
    me: MeData;
    activeServer: ServerRow | null;
    onLogout: () => void;
    onRefresh: () => Promise<void> | void;
  } = $props();

  interface PaletteItem {
    id: string;
    title: string;
    subtitle: string;
    group: string;
    icon: any;
    target?: string;
    badge?: string;
    shortcut?: string;
    score?: number;
    action: () => void | Promise<void>;
  }

  let query = $state('');
  let activeIndex = $state(0);
  let inputEl = $state<HTMLInputElement | null>(null);
  let listEl = $state<HTMLDivElement | null>(null);
  let activePlayers = $state<{ name: string }[]>([]);
  let activeOverview = $state<OverviewData | null>(null);
  let playersLoading = $state(false);

  let wasOpen = false;
  $effect(() => {
    const open = ui.paletteOpen;
    if (open && !wasOpen) {
      query = '';
      activeIndex = 0;
      setTimeout(() => inputEl?.focus(), 0);
      // Background server refreshes replace activeServer; never let that reset
      // the palette query while it is open.
      untrack(() => {
        loadPlayers();
      });
    }
    wasOpen = open;
  });

  async function loadPlayers() {
    if (!activeServer) {
      activePlayers = [];
      activeOverview = null;
      return;
    }
    playersLoading = true;
    try {
      const data = await api<OverviewData>(`/servers/${activeServer.id}/overview`);
      activeOverview = data;
      activePlayers = data.stats.players ?? [];
    } catch {
      activePlayers = [];
      activeOverview = null;
    } finally {
      playersLoading = false;
    }
  }

  function close() {
    ui.paletteOpen = false;
  }

  function go(path: string) {
    close();
    navigate(path);
  }

  async function runBackupNow() {
    if (!activeServer) return;
    const server = activeServer;
    close();
    try {
      const data = await api<BackupsData>(`/servers/${server.id}/backups`);
      const policy = data.policies.find((p) => p.default) ?? data.policies[0];
      if (!policy) {
        toast('No backup policies configured — opening Backups', 'error');
        navigate(`/mallard/servers/${server.id}/backups`);
        return;
      }
      requestConfirm({
        title: `Run ${policy.name}?`,
        body: 'Crafty will archive the server directory now using this backup policy.',
        target: server.name,
        detail: `Policy · ${policy.name} · ${policy.type === 'snapshot' ? 'Snapshot vault' : 'Zip archive'}`,
        confirmLabel: 'Run backup',
        onConfirm: async () => {
          await api(`/servers/${server.id}/backups/${policy.id}/run`, { method: 'POST' });
          toast(`Backup queued · ${policy.name}`, 'success');
          navigate(`/mallard/servers/${server.id}/backups`);
          window.dispatchEvent(new CustomEvent('mallard-server-changed', { detail: server.id }));
          await onRefresh();
        }
      });
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Could not start backup', 'error');
    }
  }

  async function runPower(action: 'start_server' | 'stop_server' | 'restart_server') {
    if (!activeServer) return;
    const server = activeServer;
    if (action === 'start_server') {
      close();
      try {
        await api(`/servers/${server.id}/actions/start_server`, { method: 'POST' });
        toast(`Start queued for ${server.name}`, 'success');
        window.dispatchEvent(new CustomEvent('mallard-server-changed', { detail: server.id }));
        await onRefresh();
      } catch (err) {
        toast(err instanceof Error ? err.message : 'Could not start server', 'error');
      }
      return;
    }
    const players = activeOverview?.stats.players ?? [];
    const online = activeOverview?.stats.online ?? server.online;
    const isRestart = action === 'restart_server';
    close();
    requestConfirm({
      title: isRestart ? `Restart ${server.name}?` : `Stop ${server.name}?`,
      body: isRestart
        ? `The server will stop and start again. Connected players will be disconnected while it restarts.`
        : `The server will be asked to stop gracefully. Connected players will be disconnected.`,
      target: server.name,
      detail:
        online > 0
          ? `${online} player${online === 1 ? '' : 's'} online${players.length ? `: ${players.map((p) => p.name).join(', ')}` : ''}`
          : 'No players online right now',
      confirmLabel: isRestart ? 'Restart server' : 'Stop server',
      tone: 'danger',
      onConfirm: async () => {
        await api(`/servers/${server.id}/actions/${action}`, { method: 'POST' });
        toast(`${isRestart ? 'Restart' : 'Stop'} queued for ${server.name}`, 'success');
        window.dispatchEvent(new CustomEvent('mallard-server-changed', { detail: server.id }));
        await onRefresh();
      }
    });
  }

  function fuzzyScore(text: string, q: string): number | null {
    const c = text.toLowerCase();
    const query = q.toLowerCase().trim();
    if (!query) return 2;
    if (c === query) return 0;
    if (c.startsWith(query)) return 0.5;
    if (c.includes(query)) return 1;
    let pos = 0;
    let gaps = 0;
    let last = -1;
    for (const ch of query) {
      if (ch === ' ') continue;
      const idx = c.indexOf(ch, pos);
      if (idx === -1) return null;
      if (last !== -1 && idx !== last + 1) gaps++;
      last = idx;
      pos = idx + 1;
    }
    return 2 + gaps * 0.15;
  }

  function buildItems(): PaletteItem[] {
    const items: PaletteItem[] = [];
    const q = query.trim().toLowerCase();
    const perms = activeServer?.permissions;
    const canCommand = Boolean(perms?.commands);

    // Explicit workflow patterns
    const lagMatch = q.match(/^lag\s+(\d+)\s*(m|h)$/);
    if (activeServer && lagMatch) {
      const raw = `${lagMatch[1]}${lagMatch[2]}`;
      const allowed = ['15m', '1h', '6h', '24h'];
      if (allowed.includes(raw)) {
        items.push({
          id: 'lag',
          title: `Open last ${raw} in the performance timeline`,
          subtitle: `Performance · aligned CPU, memory and players · ${raw}`,
          group: 'Navigate',
          icon: Activity,
          target: activeServer.name,
          shortcut: '↵',
          score: -10,
          action: () => go(`/mallard/servers/${activeServer.id}/performance?range=${raw}`)
        });
      } else {
        items.push({
          id: 'lag-unsupported',
          title: `Range ${raw} is not available yet`,
          subtitle: 'Available ranges: 15m, 1h, 6h, 24h',
          group: 'Navigate',
          icon: Activity,
          target: activeServer.name,
          score: -10,
          action: () => {}
        });
      }
    }

    const sectionServer = q.match(/^(console|overview)\s+(.+)$/);
    if (sectionServer) {
      const section = sectionServer[1] as 'console' | 'overview';
      const nameQuery = sectionServer[2];
      for (const server of me.servers) {
        const score = fuzzyScore(server.name, nameQuery);
        if (score === null) continue;
        items.push({
          id: `${section}-${server.id}`,
          title: `Open ${server.name} ${section}`,
          subtitle: `${server.running ? 'Online' : 'Offline'} · ${server.version ?? server.type}`,
          group: 'Servers',
          icon: section === 'console' ? TerminalSquare : Activity,
          target: server.name,
          score: score - 5,
          action: () => go(`/mallard/servers/${server.id}/${section}`)
        });
      }
    }

    const playerQuery = q.match(/^player\s*(.*)$/);
    if (playerQuery && activeServer) {
      const needle = playerQuery[1].trim();
      for (const player of activePlayers) {
        const score = needle ? fuzzyScore(player.name, needle) : 1;
        if (score === null) continue;
        items.push({
          id: `player-${player.name}`,
          title: `Open ${player.name}`,
          subtitle: activeServer.running
            ? 'Online player · sampled from the live server ping'
            : 'Last sampled player',
          group: 'Players',
          icon: UserRound,
          target: activeServer.name,
          score: score - 5,
          action: () =>
            go(`/mallard/servers/${activeServer.id}/overview?player=${encodeURIComponent(player.name)}`)
        });
      }
      if (!activePlayers.length && needle) {
        items.push({
          id: 'player-none',
          title: `No online player matches “${needle}”`,
          subtitle: activeServer.running
            ? 'The latest ping sample did not list that player. Player profiles arrive with the Players section.'
            : 'Server is offline — no player sample is available',
          group: 'Players',
          icon: Users,
          target: activeServer.name,
          action: () => {}
        });
      }
    }

    if (q.includes('backup')) {
      if (activeServer) {
        if (activeServer.permissions?.backup) {
          items.push({
            id: 'backup-now',
            title: 'Run backup now',
            subtitle: 'Choose the backup policy and confirm the target server',
            group: 'Actions',
            icon: Archive,
            target: activeServer.name,
            badge: 'Mallard',
            score: -6,
            action: () => runBackupNow()
          });
        } else {
          items.push({
            id: 'backup-denied',
            title: 'Run backup now',
            subtitle: 'Requires the Backup permission on this server',
            group: 'Actions',
            icon: Archive,
            target: activeServer.name,
            action: () => {}
          });
        }
        if (activeServer.permissions?.backup) {
          items.push({
            id: 'backup-page',
            title: 'Open Backups',
            subtitle: 'Policies, archives, run, download and restore',
            group: 'Navigate',
            icon: Archive,
            target: activeServer.name,
            score: -3,
            action: () => go(`/mallard/servers/${activeServer.id}/backups`)
          });
        }
      }
    }

    // Standard base items
    items.push({
      id: 'servers',
      title: 'Go to Servers',
      subtitle: 'All servers with live status, players, telemetry, alerts and backups',
      group: 'Navigate',
      icon: Server,
      action: () => go('/mallard/servers')
    });
    if (me.can_create_server) {
      items.push({
        id: 'create-server',
        title: 'Create a new server',
        subtitle: 'Set up Minecraft Java, Bedrock, Hytale, SteamCMD or a custom process',
        group: 'Navigate',
        icon: Plus,
        action: () => go('/mallard/servers/new')
      });
    }

    if (activeServer) {
      items.push({
        id: 'page-overview',
        title: 'Go to Overview',
        subtitle: activeServer.description ?? `Status, players, timeline and recent console`,
        group: 'Navigate',
        icon: Activity,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/overview`)
      });
      items.push({
        id: 'page-console',
        title: 'Go to Console',
        subtitle: 'Live logs, search, filters and contextual completion',
        group: 'Navigate',
        icon: TerminalSquare,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/console`)
      });
      items.push({
        id: 'page-players',
        title: 'Go to Players',
        subtitle: 'Online players, operators, bans and moderation',
        group: 'Navigate',
        icon: Users,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/players`)
      });
      items.push({
        id: 'page-performance',
        title: 'Go to Performance',
        subtitle: 'Aligned CPU, memory and player timeline with warnings',
        group: 'Navigate',
        icon: Gauge,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/performance`)
      });
      items.push({
        id: 'page-backups',
        title: 'Go to Backups',
        subtitle: activeServer.permissions?.backup ? 'Policies, archives, download and restore' : 'Requires the Backup permission',
        group: 'Navigate',
        icon: Archive,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/backups`)
      });
      items.push({
        id: 'page-host',
        title: 'Go to Host',
        subtitle: 'Host CPU, memory, drive space, disk and network I/O, uptime vs Java process',
        group: 'Navigate',
        icon: Cpu,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/host`)
      });
      items.push({
        id: 'page-files',
        title: 'Go to Files',
        subtitle: activeServer.permissions?.files ? 'Browse, edit, upload and delete server files' : 'Requires the Files permission',
        group: 'Navigate',
        icon: FolderOpen,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/files`)
      });
      items.push({
        id: 'page-plugins',
        title: 'Go to Worlds & plugins',
        subtitle: activeServer.permissions?.config ? 'Installed plugins, worlds, Modrinth browser, backups and rollback' : 'Installed plugins and worlds (read-only without Config)',
        group: 'Navigate',
        icon: Package,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/plugins`)
      });
      items.push({
        id: 'page-schedules',
        title: 'Go to Schedules',
        subtitle: 'Recurring and cron tasks for start, stop, restart, backup or commands',
        group: 'Navigate',
        icon: CalendarClock,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/schedules`)
      });
      items.push({
        id: 'page-config',
        title: 'Go to Config',
        subtitle: activeServer.permissions?.config ? 'Core server settings, launch command, lifecycle and network' : 'Requires the Config permission',
        group: 'Navigate',
        icon: SettingsIcon,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/config`)
      });
      items.push({
        id: 'page-update',
        title: 'Go to Update center',
        subtitle: activeServer.permissions?.config ? 'Executable update source, watcher and controlled jar updates' : 'Requires the Config permission',
        group: 'Navigate',
        icon: RefreshCw,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/update`)
      });
      items.push({
        id: 'page-webhooks',
        title: 'Go to Webhooks',
        subtitle: activeServer.permissions?.config ? 'Discord, Slack, Mattermost and Teams notifications' : 'Requires the Config permission',
        group: 'Navigate',
        icon: Webhook,
        target: activeServer.name,
        action: () => go(`/mallard/servers/${activeServer.id}/webhooks`)
      });

      const commandDenied = 'Requires the Commands permission on this server';
      items.push({
        id: 'action-start',
        title: `Start ${activeServer.name}`,
        subtitle: canCommand
          ? activeServer.running
            ? 'Server is already running'
            : 'Queue a start through Crafty'
          : `Start server · ${commandDenied}`,
        group: 'Actions',
        icon: Play,
        target: activeServer.name,
        action: () => (canCommand && !activeServer!.running ? runPower('start_server') : undefined)
      });
      items.push({
        id: 'action-restart',
        title: `Restart ${activeServer.name}`,
        subtitle: canCommand ? 'Shows target and affected players before confirmation' : `Restart server · ${commandDenied}`,
        group: 'Actions',
        icon: RotateCcw,
        target: activeServer.name,
        action: () => (canCommand && activeServer!.running ? runPower('restart_server') : undefined)
      });
      items.push({
        id: 'action-stop',
        title: `Stop ${activeServer.name}`,
        subtitle: canCommand ? 'Shows target and affected players before confirmation' : `Stop server · ${commandDenied}`,
        group: 'Actions',
        icon: Square,
        target: activeServer.name,
        action: () => (canCommand && activeServer!.running ? runPower('stop_server') : undefined)
      });
    }

    for (const server of me.servers) {
      items.push({
        id: `switch-${server.id}`,
        title: `Switch to ${server.name}`,
        subtitle: `${server.running ? 'Online' : 'Offline'} · ${server.online}/${server.max} players · ${server.version ?? server.type}`,
        group: 'Servers',
        icon: Server,
        target: server.name,
        action: () => go(`/mallard/servers/${server.id}/overview`)
      });
      items.push({
        id: `switch-console-${server.id}`,
        title: `Open ${server.name} console`,
        subtitle: `Console · ${server.running ? 'Online' : 'Offline'}`,
        group: 'Servers',
        icon: TerminalSquare,
        target: server.name,
        action: () => go(`/mallard/servers/${server.id}/console`)
      });
    }

    if (activeServer && activePlayers.length) {
      for (const player of activePlayers) {
        items.push({
          id: `online-${player.name}`,
          title: `Player ${player.name}`,
          subtitle: 'Online now · open in Overview',
          group: 'Players',
          icon: UserRound,
          target: activeServer.name,
          action: () =>
            go(`/mallard/servers/${activeServer.id}/overview?player=${encodeURIComponent(player.name)}`)
        });
      }
    }

    items.push({
      id: 'theme',
      title: `Switch to ${themeState.theme === 'dark' ? 'light' : 'dark'} theme`,
      subtitle: 'Appearance applies to this browser',
      group: 'Preferences',
      icon: themeState.theme === 'dark' ? Sun : Moon,
      action: () => {
        toggleTheme();
        close();
      }
    });
    if (me.user.superuser) {
      items.push({
        id: 'access',
        title: 'Open Users & roles',
        subtitle: 'Create users and roles, edit per-server permission masks',
        group: 'Preferences',
        icon: Users,
        action: () => {
          close();
          navigate('/mallard/settings/access');
        }
      });
      items.push({
        id: 'audit',
        title: 'Open Audit log',
        subtitle: 'Recorded actor, target, time and result entries',
        group: 'Preferences',
        icon: ScrollText,
        action: () => {
          close();
          navigate('/mallard/settings/audit');
        }
      });
      items.push({
        id: 'alerts',
        title: 'Open Retention & alerts',
        subtitle: 'Bounded metrics history, alert rules and Discord notifications',
        group: 'Preferences',
        icon: Activity,
        action: () => {
          close();
          navigate('/mallard/settings/alerts');
        }
      });
      items.push({
        id: 'panel-config',
        title: 'Go to Panel configuration',
        subtitle: 'Panel settings, passkeys, privacy and monitoring defaults',
        group: 'Preferences',
        icon: SettingsIcon,
        action: () => go('/mallard/settings/panel')
      });
    }
    items.push({
      id: 'settings',
      title: 'Open Settings & integrations',
      subtitle: 'Appearance, account, permissions, OpenMetrics and plugin status',
      group: 'Preferences',
      icon: SettingsIcon,
      action: () => {
        close();
        navigate('/mallard/settings');
      }
    });
    items.push({
      id: 'about',
      title: 'About Mallard & licenses',
      subtitle: `Built on Crafty Controller ${me.product.version} · GPLv3`,
      group: 'Preferences',
      icon: Info,
      action: () => {
        close();
        ui.aboutOpen = true;
      }
    });
    items.push({
      id: 'logout',
      title: 'Sign out',
      subtitle: `Signed in as ${me.user.username}`,
      group: 'Preferences',
      icon: LogOut,
      action: () => {
        close();
        onLogout();
      }
    });

    return items;
  }

  const filtered = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const items = buildItems();
    const scored: PaletteItem[] = [];
    for (const item of items) {
      if (item.score !== undefined) {
        scored.push({ ...item, score: item.score });
        continue;
      }
      if (!q) {
        scored.push({ ...item, score: item.group === 'Navigate' ? 0 : item.group === 'Actions' ? 1 : 3 });
        continue;
      }
      const s = fuzzyScore(`${item.title} ${item.subtitle} ${item.target ?? ''}`, q);
      if (s !== null) scored.push({ ...item, score: s + (item.group === 'Servers' ? 0.2 : 0) });
    }
    scored.sort((a, b) => (a.score ?? 9) - (b.score ?? 9));
    const seen = new Set<string>();
    return scored.filter((item) => {
      if (seen.has(item.id)) return false;
      seen.add(item.id);
      return true;
    }).slice(0, 18);
  });

  const groups = $derived.by(() => {
    const map = new Map<string, PaletteItem[]>();
    for (const item of filtered) {
      if (!map.has(item.group)) map.set(item.group, []);
      map.get(item.group)!.push(item);
    }
    const order = ['Navigate', 'Servers', 'Players', 'Actions', 'Preferences'];
    const hasQuery = query.trim().length > 0;
    const built = order
      .filter((g) => map.has(g))
      .map((g) => ({ name: g, items: map.get(g)! }))
      .concat(
        [...map.keys()]
          .filter((g) => !order.includes(g))
          .map((g) => ({ name: g, items: map.get(g)! }))
      );
    if (hasQuery) {
      // Keep the best-scoring result visually first so keyboard selection and
      // the highlighted row always agree.
      built.sort((a, b) => {
        const aScore = Math.min(...a.items.map((i) => i.score ?? 9));
        const bScore = Math.min(...b.items.map((i) => i.score ?? 9));
        return aScore - bScore;
      });
    }
    return built;
  });

  const flat = $derived(filtered);
  const activeItem = $derived(flat[Math.min(activeIndex, Math.max(0, flat.length - 1))]);

  function isDisabled(item: PaletteItem): boolean {
    if (activeServer) {
      const perms = activeServer.permissions;
      if (item.id.startsWith('action-') && !perms?.commands) return true;
      if (item.id === 'action-start' && activeServer.running) return true;
      if ((item.id === 'action-restart' || item.id === 'action-stop') && !activeServer.running) return true;
      if (item.id === 'player-none' || item.id === 'lag-unsupported' || item.id === 'backup-denied') return true;
    }
    return false;
  }

  const enabledFlat = $derived(flat.filter((item) => !isDisabled(item)));

  function move(delta: number) {
    if (!enabledFlat.length) return;
    const current = activeItem && !isDisabled(activeItem) ? enabledFlat.findIndex((i) => i.id === activeItem.id) : 0;
    let next = (current + delta + enabledFlat.length) % enabledFlat.length;
    activeIndex = flat.findIndex((i) => i.id === enabledFlat[next].id);
    setTimeout(() => {
      const el = listEl?.querySelector<HTMLElement>(`[data-idx="${activeIndex}"]`);
      el?.scrollIntoView({ block: 'nearest' });
    }, 0);
  }

  function run(item: PaletteItem | undefined) {
    if (!item || isDisabled(item)) return;
    item.action();
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      move(1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      move(-1);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      run(activeItem);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      close();
    } else if (e.key === 'Tab') {
      e.preventDefault();
    }
  }

  $effect(() => {
    query;
    activeIndex = flat.findIndex((i) => !isDisabled(i));
    if (activeIndex < 0) activeIndex = 0;
  });

  function itemIndex(item: PaletteItem): number {
    return flat.findIndex((f) => f.id === item.id);
  }
</script>

{#if ui.paletteOpen}
  <div class="palette-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) close(); }}>
    <div class="palette animate-pop" role="dialog" aria-modal="true" aria-label="Command palette">
      <div class="palette-search">
        <Search size={17} class="search-icon" />
        <input
          bind:this={inputEl}
          type="text"
          bind:value={query}
          onkeydown={onKeydown}
          placeholder="Search pages, servers, players and actions…"
          aria-label="Search commands"
          autocomplete="off"
          spellcheck="false"
        />
        <span class="kbd">Esc</span>
      </div>
      <div class="palette-body scroll-thin" bind:this={listEl} role="listbox">
        {#if groups.length === 0}
          <div class="palette-empty">
            <Search size={20} />
            <p>No results for “{query}”</p>
            <span>Try a server name, “console”, “lag 15m” or an action.</span>
          </div>
        {:else}
          {#each groups as group (group.name)}
            <div class="palette-group">
              <div class="group-label">{group.name}</div>
              {#each group.items as item (item.id)}
                {@const Icon = item.icon}
                {@const idx = itemIndex(item)}
                {@const disabled = isDisabled(item)}
                <button
                  class="palette-row"
                  class:active={idx === activeIndex && !disabled}
                  class:disabled
                  data-idx={idx}
                  role="option"
                  aria-selected={idx === activeIndex}
                  aria-disabled={disabled}
                  onmouseenter={() => { if (!disabled) activeIndex = idx; }}
                  onclick={() => run(item)}
                >
                  <span class="row-icon"><Icon size={15} /></span>
                  <span class="row-copy">
                    <span class="row-title">{item.title}</span>
                    <span class="row-sub">{item.subtitle}</span>
                  </span>
                  <span class="row-meta">
                    {#if item.target}<span class="row-target">{item.target}</span>{/if}
                    {#if item.badge}<span class="row-badge">{item.badge}</span>{/if}
                    {#if idx === activeIndex && !disabled}<ArrowRight size={13} class="row-enter" />{/if}
                  </span>
                </button>
              {/each}
            </div>
          {/each}
        {/if}
      </div>
      <div class="palette-foot">
        <span class="foot-hint"><span class="kbd">↑</span><span class="kbd">↓</span> navigate</span>
        <span class="foot-hint"><span class="kbd">↵</span> select</span>
        <span class="foot-hint"><span class="kbd">Esc</span> close</span>
        <span class="foot-note">Actions are authorized by the backend</span>
      </div>
    </div>
  </div>
{/if}

<style>
  .palette-overlay {
    position: fixed;
    inset: 0;
    z-index: 100;
    display: flex;
    justify-content: center;
    align-items: flex-start;
    padding: 11vh 16px 16px;
    background: rgba(2, 6, 5, 0.58);
    backdrop-filter: blur(5px);
  }
  .palette {
    width: min(640px, 100%);
    max-height: min(560px, 78vh);
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: 12px;
    box-shadow: var(--shadow);
    overflow: hidden;
  }
  .palette-search {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 0 14px;
    height: 50px;
    border-bottom: 1px solid var(--border);
    flex: none;
  }
  .search-icon {
    color: var(--muted);
    flex: none;
  }
  .palette-search input {
    flex: 1;
    min-width: 0;
    height: 44px;
    padding: 0;
    border: none;
    background: transparent;
    box-shadow: none;
    font-size: 14px;
    color: var(--text);
  }
  .palette-search input:focus {
    border: none;
    box-shadow: none;
  }
  .palette-body {
    overflow-y: auto;
    padding: 6px;
    min-height: 120px;
  }
  .palette-group {
    padding-bottom: 4px;
  }
  .group-label {
    padding: 9px 10px 5px;
    color: var(--faint);
    font-size: 10.5px;
    font-weight: 650;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }
  .palette-row {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 7px 9px;
    border: none;
    border-radius: 7px;
    background: transparent;
    text-align: left;
    color: var(--text-soft);
  }
  .palette-row.active {
    background: var(--accent-soft);
    color: var(--text);
  }
  .palette-row.disabled {
    opacity: 0.5;
    cursor: default;
  }
  .row-icon {
    width: 28px;
    height: 28px;
    flex: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--bg-elevated);
    color: var(--muted);
  }
  .palette-row.active .row-icon {
    color: var(--accent-bright);
    border-color: var(--accent-border);
    background: var(--accent-soft);
  }
  .row-copy {
    flex: 1;
    min-width: 0;
    display: grid;
    gap: 1px;
  }
  .row-title {
    font-size: 13px;
    font-weight: 560;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row-sub {
    color: var(--muted);
    font-size: 11.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row-meta {
    display: flex;
    align-items: center;
    gap: 6px;
    flex: none;
  }
  .row-target {
    max-width: 128px;
    padding: 2px 6px;
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--muted);
    font-size: 10.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row-badge {
    padding: 2px 6px;
    border-radius: 4px;
    background: var(--warn-soft);
    color: var(--warn);
    font-size: 10px;
    font-weight: 600;
    white-space: nowrap;
  }
  .row-enter {
    color: var(--accent-bright);
  }
  .palette-empty {
    display: grid;
    justify-items: center;
    gap: 5px;
    padding: 34px 20px;
    color: var(--muted);
    text-align: center;
  }
  .palette-empty p {
    margin: 6px 0 0;
    color: var(--text-soft);
    font-weight: 560;
  }
  .palette-empty span {
    font-size: 12px;
  }
  .palette-foot {
    flex: none;
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 8px 12px;
    border-top: 1px solid var(--border);
    background: var(--bg-elevated);
    color: var(--muted);
    font-size: 11px;
  }
  .foot-hint {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .foot-note {
    margin-left: auto;
    color: var(--faint);
  }
  @media (max-width: 640px) {
    .palette-overlay {
      padding: 10px;
    }
    .palette {
      max-height: calc(100vh - 20px);
    }
    .row-target,
    .row-badge,
    .foot-note {
      display: none;
    }
    .palette-foot {
      gap: 10px;
    }
  }
</style>
