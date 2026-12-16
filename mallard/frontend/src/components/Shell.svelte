<script lang="ts">
  import type { Snippet } from 'svelte';
  import {
    Activity,
    ChevronDown,
    ChevronsUpDown,
    Command,
    Archive,
    CalendarClock,
    Cpu,
    FolderOpen,
    Gauge,
    Info,
    LogOut,
    Menu,
    Moon,
    Package,
    Plus,
    Search,
    Server,
    Settings as SettingsIcon,
    Sun,
    TerminalSquare,
    Users,
    Webhook,
    X,
    CircleDot,
    ShieldCheck
  } from '@lucide/svelte';
  import DuckLogo from './DuckLogo.svelte';
  import { themeState, toggleTheme } from '../lib/theme.svelte';
  import { ui } from '../lib/ui.svelte';
  import { navigate, nav, type Section, type ShellPage } from '../lib/router.svelte';
  import type { MeData, ServerRow } from '../lib/types';
  import { initials } from '../lib/format';

  let {
    me,
    activeServer,
    page,
    onLogout,
    children
  }: {
    me: MeData;
    activeServer: ServerRow | null;
    page: ShellPage;
    onLogout: () => void;
    children: Snippet;
  } = $props();

  let serverMenu = $state(false);
  let userMenu = $state(false);
  let serverMenuEl = $state<HTMLDivElement | null>(null);
  let userMenuEl = $state<HTMLDivElement | null>(null);

  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);
  const shortcut = isMac ? '⌘K' : 'Ctrl K';
  const pageLabels: Record<string, string> = {
    overview: 'Overview',
    console: 'Console',
    players: 'Players',
    performance: 'Performance',
    backups: 'Backups',
    files: 'Files',
    plugins: 'Worlds & plugins',
    host: 'Host',
    schedules: 'Schedules',
    config: 'Config',
    update: 'Update center',
    webhooks: 'Webhooks',
    settings: 'Settings',
    access: 'Users & roles',
    audit: 'Audit log',
    security: 'Security',
    alerts: 'Retention & alerts',
    servers: 'Servers',
    'create-server': 'New server',
    'panel-config': 'Panel configuration'
  };

  function selectServer(server: ServerRow, section?: Section) {
    serverMenu = false;
    ui.mobileNavOpen = false;
    const sections: string[] = ['overview', 'console', 'players', 'performance', 'backups', 'files', 'plugins', 'host', 'schedules', 'config', 'update', 'webhooks'];
    const current = String(page);
    const target = section ?? (sections.includes(current) ? current : 'overview');
    navigate(`/mallard/servers/${server.id}/${target}`);
  }

  function go(section: Section) {
    ui.mobileNavOpen = false;
    if (!activeServer) return;
    navigate(`/mallard/servers/${activeServer.id}/${section}`);
  }

  function goServers() {
    serverMenu = false;
    ui.mobileNavOpen = false;
    navigate('/mallard/servers');
  }

  function goCreateServer() {
    serverMenu = false;
    ui.mobileNavOpen = false;
    navigate('/mallard/servers/new');
  }

  function openPalette() {
    ui.paletteOpen = true;
    serverMenu = false;
    userMenu = false;
  }

  function onWindowClick(e: MouseEvent) {
    const target = e.target as Node;
    if (serverMenuEl && !serverMenuEl.contains(target)) serverMenu = false;
    if (userMenuEl && !userMenuEl.contains(target)) userMenu = false;
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      serverMenu = false;
      userMenu = false;
      ui.mobileNavOpen = false;
    }
  }
</script>

<svelte:window onclick={onWindowClick} onkeydown={onKey} />

<div class="app-shell">
  {#if ui.mobileNavOpen}
    <button class="nav-backdrop" aria-label="Close navigation" onclick={() => (ui.mobileNavOpen = false)}></button>
  {/if}

  <aside class="sidebar scroll-thin" class:open={ui.mobileNavOpen} aria-label="Primary navigation">
    <div class="side-head">
      <a class="brand" href="/mallard/" aria-label="Mallard home" onclick={(e) => { e.preventDefault(); navigate('/mallard/'); }}>
        <span class="brand-mark"><DuckLogo size={25} /></span>
        <span class="brand-name">Mallard</span>
      </a>
      <button class="icon-btn mobile-close" onclick={() => (ui.mobileNavOpen = false)} aria-label="Close navigation">
        <X size={16} />
      </button>
    </div>

    <div class="side-section servers-section">
      <div class="section-label">Servers</div>
      <button class="nav-item servers-nav-item" class:active={page === 'servers'} onclick={goServers} title="All servers">
        <Server size={15} />
        <span>All servers</span>
      </button>
      {#if me.can_create_server}
        <button class="nav-item new-server-nav" class:active={page === 'create-server'} onclick={goCreateServer} title="New server">
          <Plus size={15} />
          <span>New server</span>
        </button>
      {/if}
    </div>

    <div class="side-section server-switch" bind:this={serverMenuEl}>
      <div class="section-label">Server</div>
      {#if activeServer}
        <button
          class="server-button"
          aria-haspopup="listbox"
          aria-expanded={serverMenu}
          onclick={() => (serverMenu = !serverMenu)}
        >
          <span class="server-avatar">{activeServer.name.slice(0, 1).toUpperCase()}</span>
          <span class="server-button-copy">
            <span class="server-button-name">{activeServer.name}</span>
            <span class="server-button-meta">
              <span class="status-dot" class:on={activeServer.running}></span>
              {activeServer.running ? `${activeServer.online}/${activeServer.max} online` : 'Offline'}
            </span>
          </span>
          <ChevronsUpDown size={14} class="muted" />
        </button>
        {#if serverMenu}
          <div class="server-menu animate-pop" role="listbox" aria-label="Switch server">
            <div class="menu-caption">Your servers</div>
            {#each me.servers as server (server.id)}
              <button
                class="server-option"
                class:active={server.id === activeServer.id}
                role="option"
                aria-selected={server.id === activeServer.id}
                onclick={() => selectServer(server)}
              >
                <span class="server-avatar small">{server.name.slice(0, 1).toUpperCase()}</span>
                <span class="server-option-copy">
                  <span class="server-option-name">{server.name}</span>
                  <span class="server-option-meta">{server.version ?? server.type}</span>
                </span>
                <span class="server-option-state" class:on={server.running}>
                  <CircleDot size={12} />
                  {server.running ? 'Online' : 'Offline'}
                </span>
              </button>
            {/each}
            <div class="menu-sep"></div>
            <button class="menu-row all-servers-row" role="option" aria-selected={false} onclick={goServers}>
              <Server size={13} />
              <span>All servers</span>
            </button>
          </div>
        {/if}
      {:else}
        <div class="no-server">No servers assigned</div>
      {/if}
    </div>

    <nav class="side-nav" aria-label="Workspace">
      <div class="section-label">Workspace</div>
      <button class="nav-item" class:active={page === 'overview'} disabled={!activeServer} onclick={() => go('overview')}>
        <Activity size={15} />
        <span>Overview</span>
      </button>
      <button class="nav-item" class:active={page === 'console'} disabled={!activeServer} onclick={() => go('console')}>
        <TerminalSquare size={15} />
        <span>Console</span>
      </button>
      <button class="nav-item" class:active={page === 'players'} disabled={!activeServer} onclick={() => go('players')}>
        <Users size={15} />
        <span>Players</span>
      </button>
      <button class="nav-item" class:active={page === 'performance'} disabled={!activeServer} onclick={() => go('performance')}>
        <Gauge size={15} />
        <span>Performance</span>
      </button>
      <button class="nav-item" class:active={page === 'host'} disabled={!activeServer} onclick={() => go('host')}>
        <Cpu size={15} />
        <span>Host</span>
      </button>
      <button class="nav-item" class:active={page === 'backups'} disabled={!activeServer} onclick={() => go('backups')}>
        <Archive size={15} />
        <span>Backups</span>
      </button>
      <button class="nav-item" class:active={page === 'files'} disabled={!activeServer} onclick={() => go('files')}>
        <FolderOpen size={15} />
        <span>Files</span>
      </button>
      <button class="nav-item" class:active={page === 'plugins'} disabled={!activeServer} onclick={() => go('plugins')}>
        <Package size={15} />
        <span>Plugins</span>
      </button>
      <button class="nav-item" class:active={page === 'schedules'} disabled={!activeServer} onclick={() => go('schedules')}>
        <CalendarClock size={15} />
        <span>Schedules</span>
      </button>
      <button class="nav-item" class:active={page === 'config' || page === 'update'} disabled={!activeServer} onclick={() => go('config')}>
        <SettingsIcon size={15} />
        <span>Config</span>
      </button>
      <button class="nav-item" class:active={page === 'webhooks'} disabled={!activeServer} onclick={() => go('webhooks')}>
        <Webhook size={15} />
        <span>Webhooks</span>
      </button>
    </nav>

    <div class="side-foot">
      <div class="foot-credit">
        <ShieldCheck size={13} />
        <span>Crafty {me.product.version} · GPLv3</span>
      </div>
      <button class="nav-item sub" class:active={page === 'settings' || page === 'access' || page === 'audit' || page === 'security' || page === 'alerts' || page === 'panel-config'} onclick={() => { navigate('/mallard/settings'); ui.mobileNavOpen = false; }}>
        <SettingsIcon size={14} />
        <span>Settings &amp; integrations</span>
      </button>
      <button class="nav-item sub" onclick={() => { ui.aboutOpen = true; ui.mobileNavOpen = false; }}>
        <Info size={14} />
        <span>About &amp; licenses</span>
      </button>
    </div>
  </aside>

  <div class="main-col">
    <header class="topbar">
      <div class="topbar-left">
        <button class="icon-btn menu-btn" onclick={() => (ui.mobileNavOpen = true)} aria-label="Open navigation">
          <Menu size={17} />
        </button>
        <div class="breadcrumb">
          {#if page === 'servers' || page === 'create-server' || page === 'panel-config'}
            <span class="crumb-server">Mallard</span>
            <span class="crumb-sep">/</span>
            <span class="crumb-page">{pageLabels[page] ?? 'Mallard'}</span>
          {:else if activeServer}
            <span class="crumb-server">{activeServer.name}</span>
            <span class="crumb-sep">/</span>
            <span class="crumb-page">{pageLabels[page] ?? 'Mallard'}</span>
            <span class="pill top-state" class:pill-ok={activeServer.running} class:pill-warn={!activeServer.running}>
              <span class="status-dot" class:on={activeServer.running}></span>
              {activeServer.running ? 'Online' : 'Offline'}
            </span>
          {:else}
            <span class="crumb-server">Mallard</span>
          {/if}
        </div>
      </div>
      <div class="topbar-right">
        <button class="search-trigger" onclick={openPalette} aria-label="Open command palette">
          <Search size={14} />
          <span class="search-label">Search or jump to…</span>
          <span class="kbd search-kbd">{shortcut}</span>
        </button>
        <button class="icon-btn palette-mobile" onclick={openPalette} aria-label="Search">
          <Search size={16} />
        </button>
        <button class="icon-btn" onclick={toggleTheme} aria-label="Toggle color theme" title="Toggle light/dark theme">
          {#if themeState.theme === 'dark'}<Sun size={16} />{:else}<Moon size={16} />{/if}
        </button>
        <div class="user-wrap" bind:this={userMenuEl}>
          <button class="user-button" onclick={() => (userMenu = !userMenu)} aria-haspopup="menu" aria-expanded={userMenu}>
            <span class="user-avatar">{initials(me.user.username)}</span>
            <ChevronDown size={13} class="muted hide-mobile" />
          </button>
          {#if userMenu}
            <div class="user-menu animate-pop" role="menu">
              <div class="user-menu-head">
                <div class="user-menu-name">{me.user.username}</div>
                <div class="user-menu-role">{me.user.superuser ? 'Super user' : me.user.roles.join(', ') || 'Server role'}</div>
              </div>
              <button class="menu-row" role="menuitem" onclick={() => { userMenu = false; ui.aboutOpen = true; }}>
                <Info size={14} /> About Mallard
              </button>
              <button class="menu-row" role="menuitem" onclick={() => { userMenu = false; openPalette(); }}>
                <Command size={14} /> Command palette
              </button>
              <div class="menu-sep"></div>
              <button class="menu-row danger" role="menuitem" onclick={() => { userMenu = false; onLogout(); }}>
                <LogOut size={14} /> Sign out
              </button>
            </div>
          {/if}
        </div>
      </div>
    </header>

    <main class="content">
      {@render children()}
    </main>
  </div>
</div>

<style>
  .app-shell {
    display: flex;
    height: 100%;
    background: var(--bg);
    overflow: hidden;
  }
  .sidebar {
    width: 236px;
    flex: none;
    display: flex;
    flex-direction: column;
    background: var(--sidebar);
    border-right: 1px solid var(--border);
    overflow-y: auto;
    z-index: 40;
  }
  .side-head {
    height: 48px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 14px;
    border-bottom: 1px solid var(--border);
  }
  .brand {
    display: inline-flex;
    align-items: center;
    gap: 9px;
    color: var(--text);
    text-decoration: none;
  }
  .brand-mark {
    display: inline-flex;
    color: var(--accent);
  }
  .brand-name {
    font-size: 15px;
    font-weight: 650;
    letter-spacing: -0.02em;
  }
  .mobile-close,
  .menu-btn {
    display: none;
  }
  .side-section {
    position: relative;
    padding: 12px 10px 10px;
    border-bottom: 1px solid var(--border);
  }
  .servers-section {
    display: grid;
    gap: 2px;
  }
  .servers-section .section-label {
    grid-column: 1 / -1;
  }
  .servers-section .nav-item {
    height: 30px;
  }
  .all-servers-row {
    font-size: 12px;
  }
  .section-label {
    padding: 0 6px 6px;
    color: var(--faint);
    font-size: 10.5px;
    font-weight: 650;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }
  .section-label.second {
    margin-top: 16px;
  }
  .server-button {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 7px 7px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
    text-align: left;
    transition: border-color 120ms ease, background 120ms ease;
  }
  .server-button:hover {
    border-color: var(--border-strong);
    background: var(--surface-hover);
  }
  .server-avatar {
    width: 28px;
    height: 28px;
    flex: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 7px;
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    color: var(--accent-bright);
    font-size: 12px;
    font-weight: 700;
  }
  .server-avatar.small {
    width: 24px;
    height: 24px;
    font-size: 11px;
    border-radius: 6px;
  }
  .server-button-copy {
    min-width: 0;
    flex: 1;
    display: grid;
    gap: 1px;
  }
  .server-button-name {
    font-size: 12.5px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .server-button-meta {
    display: flex;
    align-items: center;
    gap: 5px;
    color: var(--muted);
    font-size: 11px;
    font-variant-numeric: tabular-nums;
  }
  .status-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--faint);
    flex: none;
  }
  .status-dot.on {
    background: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .server-menu {
    position: absolute;
    left: 10px;
    right: 10px;
    top: calc(100% - 4px);
    z-index: 50;
    padding: 5px;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: 9px;
    box-shadow: var(--shadow);
  }
  .menu-caption {
    padding: 5px 7px 4px;
    color: var(--faint);
    font-size: 10.5px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.07em;
  }
  .server-option {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 7px;
    border: none;
    border-radius: 6px;
    background: transparent;
    text-align: left;
  }
  .server-option:hover,
  .server-option.active {
    background: var(--surface-hover);
  }
  .server-option-copy {
    min-width: 0;
    flex: 1;
    display: grid;
  }
  .server-option-name {
    font-size: 12.5px;
    font-weight: 580;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .server-option-meta {
    color: var(--muted);
    font-size: 10.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .server-option-state {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    color: var(--faint);
    font-size: 10.5px;
    font-weight: 550;
  }
  .server-option-state.on {
    color: var(--accent-bright);
  }
  .no-server {
    padding: 8px;
    color: var(--muted);
    font-size: 12px;
  }
  .side-nav {
    padding: 12px 10px;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .nav-item {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 9px;
    height: 31px;
    padding: 0 8px;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: var(--muted);
    font-size: 12.5px;
    font-weight: 540;
    text-align: left;
    text-decoration: none;
    transition: background 110ms ease, color 110ms ease;
  }
  .nav-item:hover:not(:disabled) {
    background: var(--surface-hover);
    color: var(--text);
  }
  .nav-item.active {
    background: var(--accent-soft);
    color: var(--accent-bright);
  }
  .nav-item.active :global(svg) {
    color: var(--accent-bright);
  }
  .nav-item.sub {
    color: var(--muted);
    font-size: 12px;
  }
  .nav-item:disabled {
    opacity: 0.4;
  }
  .side-foot {
    margin-top: auto;
    padding: 12px 10px 10px;
    border-top: 1px solid var(--border);
    display: grid;
    gap: 4px;
  }
  .foot-credit {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 0 8px 6px;
    color: var(--faint);
    font-size: 10.5px;
  }
  .main-col {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .topbar {
    height: 48px;
    flex: none;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 0 16px;
    background: var(--bg-elevated);
    border-bottom: 1px solid var(--border);
  }
  .topbar-left {
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .breadcrumb {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    font-size: 12.5px;
  }
  .crumb-server {
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .crumb-sep {
    color: var(--faint);
  }
  .crumb-page {
    color: var(--muted);
  }
  .top-state {
    margin-left: 2px;
  }
  .topbar-right {
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .search-trigger {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    height: 30px;
    width: 220px;
    padding: 0 7px 0 9px;
    margin-right: 4px;
    border: 1px solid var(--border);
    border-radius: 7px;
    background: var(--bg);
    color: var(--muted);
    font-size: 12px;
    transition: border-color 120ms ease, color 120ms ease;
  }
  .search-trigger:hover {
    border-color: var(--border-strong);
    color: var(--text-soft);
  }
  .search-label {
    flex: 1;
    text-align: left;
  }
  .palette-mobile {
    display: none;
  }
  .user-wrap {
    position: relative;
  }
  .user-button {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    height: 30px;
    padding: 0 5px;
    border: 1px solid transparent;
    border-radius: 7px;
    background: transparent;
  }
  .user-button:hover {
    background: var(--surface-hover);
  }
  .user-avatar {
    width: 24px;
    height: 24px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 6px;
    background: var(--surface-active);
    border: 1px solid var(--border-strong);
    color: var(--text-soft);
    font-size: 10.5px;
    font-weight: 650;
  }
  .user-menu {
    position: absolute;
    right: 0;
    top: calc(100% + 6px);
    width: 216px;
    z-index: 60;
    padding: 5px;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: 9px;
    box-shadow: var(--shadow);
  }
  .user-menu-head {
    padding: 7px 8px 8px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 4px;
  }
  .user-menu-name {
    font-size: 12.5px;
    font-weight: 620;
  }
  .user-menu-role {
    color: var(--muted);
    font-size: 11px;
  }
  .menu-row {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 7px 8px;
    border: none;
    border-radius: 5px;
    background: transparent;
    color: var(--text-soft);
    font-size: 12.5px;
    text-align: left;
  }
  .menu-row:hover {
    background: var(--surface-hover);
    color: var(--text);
  }
  .menu-row.danger {
    color: var(--danger);
  }
  .menu-sep {
    height: 1px;
    margin: 4px 0;
    background: var(--border);
  }
  .content {
    flex: 1;
    min-height: 0;
    position: relative;
    overflow: hidden;
    background: var(--bg);
  }
  .nav-backdrop {
    display: none;
  }
  .muted {
    color: var(--muted);
  }
  .hide-mobile {
    display: block;
  }

  @media (max-width: 1023px) {
    .sidebar {
      position: fixed;
      inset: 0 auto 0 0;
      transform: translateX(-102%);
      transition: transform 160ms ease;
      box-shadow: var(--shadow);
    }
    .sidebar.open {
      transform: translateX(0);
    }
    .mobile-close,
    .menu-btn {
      display: inline-flex;
    }
    .nav-backdrop {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 35;
      border: none;
      background: rgba(0, 0, 0, 0.45);
    }
  }

  @media (max-width: 640px) {
    .topbar {
      padding: 0 10px;
    }
    .search-trigger {
      display: none;
    }
    .palette-mobile {
      display: inline-flex;
    }
    .crumb-sep,
    .crumb-page {
      display: none;
    }
    .top-state {
      margin-left: 0;
    }
    .hide-mobile {
      display: none;
    }
  }
</style>
