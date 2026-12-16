<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    ArrowUpCircle,
    Check,
    Download,
    ExternalLink,
    Globe2,
    History,
    Info,
    LoaderCircle,
    LockKeyhole,
    Package,
    Pencil,
    RefreshCw,
    RotateCcw,
    Search,
    ShieldAlert,
    Trash2
  } from '@lucide/svelte';
  import { api, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type {
    ModrinthResult,
    ModrinthUpdate,
    ModrinthVersion,
    PluginBackup,
    PluginJar,
    PluginsData,
    ServerRow
  } from '../lib/types';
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

  let data = $state<PluginsData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let denied = $state(false);
  let busy = $state<string | null>(null);

  let query = $state('');
  let searchResults = $state<ModrinthResult[]>([]);
  let searchLoading = $state(false);
  let searchError = $state('');
  let searchedQuery = $state('');
  let selectedProject: ModrinthResult | null = $state(null);
  let versions = $state<ModrinthVersion[]>([]);
  let versionsLoading = $state(false);
  let versionsError = $state('');

  let updates = $state<Record<string, ModrinthUpdate>>({});
  let updatesMessage = $state('');
  let updatesLoading = $state(false);

  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const canEdit = $derived(Boolean(data?.permissions.config));
  const running = $derived(Boolean(data?.running));

  function describeError(err: unknown): string {
    return err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Operation failed';
  }

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<PluginsData>(`/servers/${serverId}/plugins`);
      denied = false;
      error = '';
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (!data && status === 403) denied = true;
      else if (!data) error = describeError(err);
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    serverId;
    data = null;
    denied = false;
    error = '';
    searchResults = [];
    selectedProject = null;
    versions = [];
    updates = {};
    updatesMessage = '';
    searchError = '';
    versionsError = '';
    load();
  });

  onMount(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, 10000);
    return () => window.clearInterval(timer);
  });

  function compatPill(status: string): string {
    if (status === 'compatible') return 'pill-ok';
    if (status === 'incompatible') return 'pill-danger';
    return 'pill-warn';
  }

  function compatLabel(status: string): string {
    if (status === 'compatible') return 'Compatible';
    if (status === 'incompatible') return 'Incompatible';
    return 'Unknown';
  }

  async function runSearch(e: SubmitEvent) {
    e.preventDefault();
    if (searchLoading || !data) return;
    const q = query.trim();
    if (q.length < 2) {
      searchError = 'Enter at least 2 characters to search Modrinth.';
      return;
    }
    searchError = '';
    searchLoading = true;
    selectedProject = null;
    versions = [];
    versionsError = '';
    try {
      const res = await api<{ query: string; game_version: string; results: ModrinthResult[] }>(
        `/servers/${serverId}/plugins/search?q=${encodeURIComponent(q)}`
      );
      searchResults = res.results;
      searchedQuery = res.query;
    } catch (err) {
      searchError = describeError(err);
      searchResults = [];
    } finally {
      searchLoading = false;
    }
  }

  async function showVersions(project: ModrinthResult) {
    if (versionsLoading || !data) return;
    selectedProject = project;
    versions = [];
    versionsError = '';
    versionsLoading = true;
    try {
      const res = await api<{ versions: ModrinthVersion[] }>(
        `/servers/${serverId}/plugins/versions?project_id=${encodeURIComponent(project.project_id)}`
      );
      versions = res.versions;
    } catch (err) {
      versionsError = describeError(err);
    } finally {
      versionsLoading = false;
    }
  }

  function installVersion(version: ModrinthVersion, project: ModrinthResult | null, replaceFilename?: string) {
    if (!data || busy) return;
    if (!canEdit) {
      toast('Installing plugins requires the Config permission', 'error');
      return;
    }
    if (running) {
      toast('Stop the server before installing plugins', 'error');
      return;
    }
    const title = project?.title ?? version.name ?? selectedProject?.title ?? 'selected plugin';
    requestConfirm({
      title: `Install ${title} ${version.version_number}?`,
      body: `Mallard downloads ${version.filename} from the official Modrinth CDN, verifies its SHA-512 hash and size, saves a recoverable backup of affected plugin jars under plugins/.mallard-plugin-backups, then writes the jar. Start the server afterwards to load it.`,
      target: displayName,
      detail: `${bytes(version.file_size)} · ${version.loaders.join(', ')} · Minecraft ${version.game_versions.slice(0, 4).join(', ')}${replaceFilename ? ` · replaces ${replaceFilename}` : ''}`,
      confirmLabel: 'Download & install',
      tone: 'danger',
      onConfirm: async () => {
        busy = `install:${version.id}`;
        try {
          const body: Record<string, unknown> = {
            project_id: version.project_id,
            version_id: version.id
          };
          if (replaceFilename) body.replace_filename = replaceFilename;
          const res = await api<{ installed: PluginJar }>(`/servers/${serverId}/plugins/install`, {
            method: 'POST',
            body: JSON.stringify(body)
          });
          toast(`Installed ${res.installed.name} ${res.installed.version || '(unknown version)'}`, 'success');
          await load(true);
          onRefresh();
        } catch (err) {
          toast(describeError(err), 'error');
          throw err;
        } finally {
          busy = null;
        }
      }
    });
  }

  async function checkUpdates() {
    if (updatesLoading || !data) return;
    updatesError = '';
    updatesMessage = '';
    updatesLoading = true;
    busy = 'updates';
    try {
      const res = await api<{ checked: number; updates: ModrinthUpdate[] }>(`/servers/${serverId}/plugins/updates`);
      const map: Record<string, ModrinthUpdate> = {};
      for (const item of res.updates) map[item.installed_filename] = item;
      updates = map;
      if (res.checked === 0) updatesMessage = 'No valid plugin jars to check.';
      else if (res.updates.length === 0) updatesMessage = `Checked ${res.checked} jar${res.checked === 1 ? '' : 's'}; none matched Modrinth.`;
      else updatesMessage = `Checked ${res.checked} jar${res.checked === 1 ? '' : 's'}; ${res.updates.length} recognized on Modrinth.`;
      toast('Update check complete', 'success');
    } catch (err) {
      updatesMessage = describeError(err);
      toast(updatesMessage, 'error');
    } finally {
      updatesLoading = false;
      busy = null;
    }
  }

  let updatesError = $state('');

  function updateFor(plugin: PluginJar): ModrinthUpdate | null {
    const match = updates[plugin.filename];
    if (!match?.latest) return null;
    return match;
  }

  function hasUpdate(plugin: PluginJar): boolean {
    const match = updateFor(plugin);
    if (!match) return false;
    const latest = match.latest;
    if (!latest.sha512) return true;
    return latest.sha512.toLowerCase() !== plugin.sha512.toLowerCase();
  }

  function removePlugin(plugin: PluginJar) {
    if (!data || busy) return;
    if (running) {
      toast('Stop the server before removing plugins', 'error');
      return;
    }
    requestConfirm({
      title: `Remove ${plugin.name}?`,
      body: 'Mallard saves a recoverable backup of this jar under plugins/.mallard-plugin-backups, then removes it from plugins/. The server must be stopped; existing plugin data/config folders are left untouched.',
      target: displayName,
      detail: `${plugin.filename} · ${bytes(plugin.size_bytes)}${plugin.version ? ` · v${plugin.version}` : ''}`,
      confirmLabel: 'Back up & remove',
      tone: 'danger',
      onConfirm: async () => {
        busy = `remove:${plugin.filename}`;
        try {
          await api(`/servers/${serverId}/plugins/remove`, {
            method: 'POST',
            body: JSON.stringify({ filename: plugin.filename })
          });
          toast(`Removed ${plugin.filename} with backup`, 'success');
          delete updates[plugin.filename];
          await load(true);
          onRefresh();
        } catch (err) {
          toast(describeError(err), 'error');
          throw err;
        } finally {
          busy = null;
        }
      }
    });
  }

  type WorldActionResponse = {
    action?: string;
    name?: string;
    new_name?: string;
    updated_properties?: boolean;
    backup?: { filename?: string; size_bytes?: number; created_at?: string } | null;
  };

  function worldActionBlocked(): boolean {
    if (busy) return true;
    if (!canEdit) {
      toast('Changing worlds requires the Config permission', 'error');
      return true;
    }
    if (running) {
      toast('Stop the server before changing worlds', 'error');
      return true;
    }
    return false;
  }

  function backupWorld(world: { folder: string; kind: string; size_bytes: number; file_count: number }) {
    if (!data || worldActionBlocked()) return;
    requestConfirm({
      title: `Back up world ${world.folder}?`,
      body: 'Mallard creates a zip backup of this world folder in the backend backup directory and leaves the world untouched. The server must be stopped.',
      target: displayName,
      detail: `${world.folder} · ${world.kind} · ${bytes(world.size_bytes)} · ${world.file_count} file${world.file_count === 1 ? '' : 's'}`,
      confirmLabel: 'Back up world',
      onConfirm: async () => {
        busy = `world-backup:${world.folder}`;
        try {
          const res = await api<WorldActionResponse>(`/servers/${serverId}/worlds/action`, {
            method: 'POST',
            body: JSON.stringify({ action: 'backup', name: world.folder })
          });
          const filename = res.backup?.filename ?? '';
          const size = res.backup?.size_bytes !== undefined ? ` (${bytes(res.backup.size_bytes)})` : '';
          toast(`Backed up world ${world.folder}${filename ? ` · ${filename}${size}` : ''}`, 'success');
          await load(true);
          onRefresh();
        } catch (err) {
          toast(describeError(err), 'error');
          throw err;
        } finally {
          busy = null;
        }
      }
    });
  }

  function renameWorld(world: { folder: string; kind: string; size_bytes: number; file_count: number }) {
    if (!data || worldActionBlocked()) return;
    requestConfirm({
      title: `Rename world ${world.folder}?`,
      body: 'Renames the world folder on disk. If this is the active level-name, server.properties is updated too. The server must be stopped.',
      target: displayName,
      detail: `${world.folder} · ${world.kind} · ${bytes(world.size_bytes)} · ${world.file_count} files`,
      confirmLabel: 'Rename world',
      input: { label: 'New folder name', placeholder: world.folder, required: true, value: world.folder },
      onConfirm: async (inputValue) => {
        const newName = (inputValue ?? '').trim();
        if (!/^[A-Za-z0-9._-]{1,64}$/.test(newName)) {
          throw new Error('World folder names may only contain letters, digits, dot, underscore and hyphen (1–64 characters).');
        }
        if (newName === '.' || newName === '..') {
          throw new Error('Enter a valid world folder name.');
        }
        if (newName === world.folder) {
          throw new Error('Enter a different folder name.');
        }
        busy = `world-rename:${world.folder}`;
        try {
          const res = await api<WorldActionResponse>(`/servers/${serverId}/worlds/action`, {
            method: 'POST',
            body: JSON.stringify({ action: 'rename', name: world.folder, new_name: newName })
          });
          toast(`Renamed world ${world.folder} to ${newName}${res.updated_properties ? '; server.properties level-name updated' : ''}`, 'success');
          await load(true);
          onRefresh();
        } catch (err) {
          toast(describeError(err), 'error');
          throw err;
        } finally {
          busy = null;
        }
      }
    });
  }

  function deleteWorld(world: { folder: string; kind: string; size_bytes: number; file_count: number }) {
    if (!data || worldActionBlocked()) return;
    requestConfirm({
      title: `Delete world ${world.folder}?`,
      body: 'A recoverable zip backup is created first, then the world folder is permanently removed from the server directory. Type the world folder name to confirm.',
      target: displayName,
      detail: `${world.folder} · ${world.kind} · ${bytes(world.size_bytes)} · ${world.file_count} files`,
      confirmLabel: 'Delete world',
      tone: 'danger',
      input: { label: `Type ${world.folder} to confirm`, placeholder: world.folder, required: true, value: '' },
      onConfirm: async (inputValue) => {
        const confirmName = (inputValue ?? '').trim();
        if (confirmName !== world.folder) {
          throw new Error('World name does not match');
        }
        busy = `world-delete:${world.folder}`;
        try {
          const res = await api<WorldActionResponse>(`/servers/${serverId}/worlds/action`, {
            method: 'POST',
            body: JSON.stringify({ action: 'delete', name: world.folder, confirm_name: confirmName })
          });
          const filename = res.backup?.filename;
          toast(`Deleted world ${world.folder}${filename ? ` (backup: ${filename})` : ''}`, 'success');
          await load(true);
          onRefresh();
        } catch (err) {
          toast(describeError(err), 'error');
          throw err;
        } finally {
          busy = null;
        }
      }
    });
  }

  function rollbackBackup(backup: PluginBackup) {
    if (!data || busy) return;
    if (running) {
      toast('Stop the server before rolling back plugin backups', 'error');
      return;
    }
    const affected = backup.affected
      .map((a) => `${a.existed ? 'restore' : 'remove'} ${a.filename}`)
      .join(', ');
    requestConfirm({
      title: `Roll back "${backup.summary}"?`,
      body: 'Mallard restores jars that existed before the operation and removes jars that the operation created. Any newer changes to those exact jar files are overwritten. The server must be stopped.',
      target: displayName,
      detail: `${backup.created_at} · ${affected || 'no files recorded'}`,
      confirmLabel: 'Roll back now',
      tone: 'danger',
      onConfirm: async () => {
        busy = `rollback:${backup.id}`;
        try {
          await api(`/servers/${serverId}/plugins/rollback`, {
            method: 'POST',
            body: JSON.stringify({ backup_id: backup.id })
          });
          toast('Plugin backup restored', 'success');
          updates = {};
          updatesMessage = '';
          await load(true);
          onRefresh();
        } catch (err) {
          toast(describeError(err), 'error');
          throw err;
        } finally {
          busy = null;
        }
      }
    });
  }
</script>

<svelte:head><title>{displayName} · Worlds &amp; plugins · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Worlds &amp; plugins</h1>
          <span class="pill">{displayName}</span>
          {#if data}
            <span class="pill">{data.server_version || 'Version not recorded'}</span>
            <span class="pill" class:pill-ok={!data.running} class:pill-warn={data.running}>{data.running ? 'Server online' : 'Server stopped'}</span>
          {/if}
        </div>
        <p class="head-sub">Installed plugin jars with real plugin.yml metadata and API compatibility, world folders, Modrinth search/install and recoverable plugin backups</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh plugins and worlds" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => navigate(`/mallard/servers/${serverId}/files?path=plugins`)}><ExternalLink size={12} /> Open plugin files</button>
      </div>
    </header>

    {#if denied}
      <div class="state"><LockKeyhole size={22} /><h2>Server access required</h2><p>This account does not have access to this server.</p></div>
    {:else if error && !data}
      <div class="state"><AlertTriangle size={22} /><h2>Could not load plugins and worlds</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Reading plugin jars and worlds…</div>
    {:else if data}
      {#if !canEdit}
        <div class="banner warn"><LockKeyhole size={14} /><span>Read-only view: your role does not have the Config permission on this server. Modrinth search, installation, removal and rollback are rejected by the backend.</span></div>
      {:else if running}
        <div class="banner neutral"><Info size={14} /><span>The server is online. Installing, removing or rolling back plugin jars requires the server to be stopped first so Windows file locks and Paper's plugin loader cannot conflict; stop it from Overview.</span></div>
      {:else}
        <div class="banner info"><Info size={14} /><span>Server is stopped: installs, removals and rollbacks are available. Every change verifies free space, records a recoverable jar backup under <code>plugins/.mallard-plugin-backups</code> and writes an audit log entry.</span></div>
      {/if}

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Package size={15} /> Installed plugins <span class="count-pill">{data.plugins.length}</span></h2>
            <p class="sub">Read from <code>plugins/*.jar</code> metadata; Paper-bundled tools such as spark are not jar files and are listed under Performance diagnostics.</p>
          </div>
          {#if canEdit}
            <button class="btn" onclick={checkUpdates} disabled={updatesLoading || busy !== null || data.plugins.length === 0} title="Check installed jars against Modrinth">
              {#if updatesLoading}<LoaderCircle size={13} class="spin" /> Checking…{:else}<RefreshCw size={13} /> Check Modrinth updates{/if}
            </button>
          {/if}
        </div>
        {#if updatesError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{updatesError}</span></div>{/if}
        {#if updatesMessage}<p class="updates-note"><Info size={12} /> {updatesMessage}</p>{/if}
        {#if data.plugins.length === 0}
          <div class="empty">
            <Package size={18} />
            <div><strong>No plugin jars installed</strong><p>Use the Modrinth browser below (with the server stopped) or upload jars through Files into <code>plugins/</code>. The Mallard Bridge plugin and Paper's bundled spark are not counted here.</p></div>
          </div>
        {:else}
          <div class="list">
            {#each data.plugins as plugin (plugin.filename)}
              {@const upd = updateFor(plugin)}
              <article class="row-card" class:invalid={!plugin.valid}>
                <div class="row-main">
                  <div class="row-title">
                    <strong>{plugin.name}</strong>
                    {#if plugin.version}<span class="pill">v{plugin.version}</span>{/if}
                    {#if plugin.api_version}<span class="pill mono">api {plugin.api_version}</span>{/if}
                    <span class="pill" class:pill-ok={plugin.compatibility.status === 'compatible'} class:pill-danger={plugin.compatibility.status === 'incompatible'} class:pill-warn={plugin.compatibility.status === 'unknown'}>{compatLabel(plugin.compatibility.status)}</span>
                    {#if !plugin.valid}<span class="pill pill-danger">Invalid jar</span>{/if}
                    {#if upd && hasUpdate(plugin)}<span class="pill pill-warn"><ArrowUpCircle size={11} /> Update available</span>{/if}
                    {#if upd && !hasUpdate(plugin)}<span class="pill pill-ok"><Check size={11} /> Up to date</span>{/if}
                  </div>
                  <div class="row-meta">
                    <span class="mono file">{plugin.filename}</span>
                    <span class="sep">·</span>
                    <span>{bytes(plugin.size_bytes)}</span>
                    <span class="sep">·</span>
                    <span>modified {plugin.modified_at ? relativeTime(plugin.modified_at) : 'unknown'}</span>
                    {#if plugin.authors.length}<span class="sep">·</span><span>{plugin.authors.join(', ')}</span>{/if}
                  </div>
                  {#if plugin.description}<p class="desc">{plugin.description}</p>{/if}
                  {#if plugin.valid}
                    <p class="compat-detail">{plugin.compatibility.detail}</p>
                  {:else}
                    <p class="compat-detail err">{plugin.parse_error}</p>
                  {/if}
                  {#if upd?.latest}
                    <p class="update-line">
                      <ArrowUpCircle size={12} /> Modrinth latest compatible: <strong>{upd.latest.version_number}</strong> · {upd.latest.filename} · {bytes(upd.latest.file_size)} · {formatDateTime(upd.latest.date_published)}
                    </p>
                  {/if}
                </div>
                <div class="row-actions">
                  {#if upd?.latest && hasUpdate(plugin)}
                    <button class="btn small btn-primary" onclick={() => installVersion(upd.latest, null, plugin.filename)} disabled={!canEdit || running || busy !== null} title={running ? 'Stop the server before installing updates' : 'Download, back up and replace this plugin jar'}>
                      {#if busy === `install:${upd.latest.id}`}<LoaderCircle size={12} class="spin" /> Installing…{:else}<Download size={12} /> Install update{/if}
                    </button>
                  {/if}
                  <button class="btn small btn-danger" onclick={() => removePlugin(plugin)} disabled={!canEdit || running || busy !== null} title={running ? 'Stop the server before removing plugins' : 'Back up and remove this jar'}>
                    <Trash2 size={12} /> Remove
                  </button>
                </div>
              </article>
            {/each}
          </div>
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Globe2 size={15} /> Worlds <span class="count-pill">{data.worlds.length}</span></h2>
            <p class="sub">Folders containing a real <code>level.dat</code>, distinguished from the Java process; sizes are measured on disk. Rename, back up or delete worlds here; open a world folder in Files to edit individual files. Mutations require Config permission and the server stopped.</p>
          </div>
        </div>
        {#if data.worlds.length === 0}
          <div class="empty"><Globe2 size={18} /><div><strong>No world folders found</strong><p>No directory under the server path contains a level.dat file yet. Start the server once to generate the default world.</p></div></div>
        {:else}
          <div class="table-wrap scroll-thin">
            <table class="world-table">
              <thead><tr><th>World</th><th>Folder</th><th>Kind</th><th>Size</th><th>Files</th><th>level.dat modified</th><th>Actions</th></tr></thead>
              <tbody>
                {#each data.worlds as world (world.folder)}
                  <tr>
                    <td><strong>{world.folder}</strong>{#if world.default}<span class="pill pill-info tiny">Default</span>{/if}</td>
                    <td class="mono">{world.folder}</td>
                    <td><span class="pill">{world.kind}</span></td>
                    <td class="tabular">{bytes(world.size_bytes)}</td>
                    <td class="tabular">{world.file_count}</td>
                    <td>{formatDateTime(world.level_dat_modified_at)}</td>
                    <td>
                      <div class="world-actions">
                        <button class="btn small" onclick={() => navigate(`/mallard/servers/${serverId}/files?path=${encodeURIComponent(world.folder)}`)} title="Open this world folder in Files"><ExternalLink size={12} /> Files</button>
                        <button class="btn small" onclick={() => backupWorld(world)} disabled={!canEdit || running || busy !== null} title={!canEdit ? 'Requires Config permission' : running ? 'Stop the server before changing worlds' : 'Back up this world as a zip archive'}><Download size={12} /> Backup</button>
                        <button class="btn small" onclick={() => renameWorld(world)} disabled={!canEdit || running || busy !== null} title={!canEdit ? 'Requires Config permission' : running ? 'Stop the server before changing worlds' : 'Rename this world folder'}><Pencil size={12} /> Rename</button>
                        <button class="btn small btn-danger" onclick={() => deleteWorld(world)} disabled={!canEdit || running || busy !== null} title={!canEdit ? 'Requires Config permission' : running ? 'Stop the server before changing worlds' : 'Back up and delete this world'}><Trash2 size={12} /> Delete</button>
                      </div>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          {#if running}
            <p class="hint"><Info size={12} /> Stop the server before backing up, renaming or deleting worlds; world folder editing is available in Files.</p>
          {:else if !canEdit}
            <p class="hint"><LockKeyhole size={12} /> World mutations require the Config permission; Files opens read-only or per your role.</p>
          {/if}
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Search size={15} /> Modrinth plugin browser</h2>
            <p class="sub">Search is server-side through the Modrinth API, filtered to plugins for Minecraft {data.game_version || 'this server version'}. Installation downloads the selected version from the official Modrinth CDN only after SHA-512/size verification and a jar backup; updates are opt-in, never automatic.</p>
          </div>
        </div>
        {#if !canEdit}
          <div class="empty"><LockKeyhole size={17} /><div><strong>Modrinth browser requires Config permission</strong><p>Ask an administrator to update your role; installed plugin metadata above remains visible.</p></div></div>
        {:else}
          <form class="search-form" onsubmit={runSearch}>
            <div class="search-box">
              <Search size={14} />
              <input type="search" bind:value={query} placeholder="Search Modrinth plugins, e.g. luckperms" aria-label="Search Modrinth plugins" disabled={searchLoading} maxlength="64" />
            </div>
            <button type="submit" class="btn btn-primary" disabled={searchLoading || busy !== null}>{#if searchLoading}<LoaderCircle size={13} class="spin" /> Searching…{:else}<Search size={13} /> Search Modrinth{/if}</button>
          </form>
          {#if searchError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{searchError}</span></div>{/if}
          {#if searchedQuery && searchResults.length === 0 && !searchLoading && !searchError}
            <div class="empty compact"><Info size={16} /><div><strong>No compatible plugins found for “{searchedQuery}”</strong><p>Modrinth returned no plugin projects for Minecraft {data.game_version}. Try another name.</p></div></div>
          {/if}
          {#if searchResults.length > 0}
            <div class="search-results">
              {#each searchResults as result (result.project_id)}
                <article class="result-card" class:selected={selectedProject?.project_id === result.project_id}>
                  <div class="result-main">
                    <div class="result-title">
                      <strong>{result.title}</strong>
                      <span class="pill">by {result.author || 'unknown'}</span>
                      <span class="pill">{result.downloads.toLocaleString()} downloads</span>
                      {#each result.categories as cat (cat)}<span class="pill tiny">{cat}</span>{/each}
                    </div>
                    <p class="desc">{result.description || 'No description provided.'}</p>
                  </div>
                  <button class="btn small" onclick={() => showVersions(result)} disabled={versionsLoading || busy !== null}>
                    {#if versionsLoading && selectedProject?.project_id === result.project_id}<LoaderCircle size={12} class="spin" /> Loading…{:else}Show versions{/if}
                  </button>
                </article>
              {/each}
            </div>
          {/if}
          {#if selectedProject}
            <div class="versions-panel">
              <div class="versions-head">
                <h3>Versions · {selectedProject.title}</h3>
                <span class="pill">{versions.length} compatible</span>
              </div>
              {#if versionsLoading}
                <div class="loading"><LoaderCircle size={15} class="spin" /> Loading compatible versions…</div>
              {:else if versionsError}
                <div class="form-error" role="alert"><AlertTriangle size={13} /><span>{versionsError}</span></div>
              {:else if versions.length === 0}
                <div class="empty compact"><Info size={16} /><div><strong>No compatible versions found</strong><p>Modrinth has no version of this project for Minecraft {data.game_version} with Paper/Bukkit-compatible loaders.</p></div></div>
              {:else}
                <div class="version-list">
                  {#each versions as version (version.id)}
                    <div class="version-row">
                      <div class="version-main">
                        <strong>{version.version_number} <span class="pill tiny">{version.version_type}</span></strong>
                        <small>{version.name || version.filename}</small>
                        <span class="mono vfile">{version.filename} · {bytes(version.file_size)} · {version.loaders.join(', ')} · {formatDateTime(version.date_published)}</span>
                      </div>
                      <button class="btn small btn-primary" onclick={() => installVersion(version, selectedProject)} disabled={!canEdit || running || busy !== null} title={running ? 'Stop the server before installing plugins' : 'Download, verify, back up and install this jar'}>
                        {#if busy === `install:${version.id}`}<LoaderCircle size={12} class="spin" /> Installing…{:else}<Download size={12} /> Install{/if}
                      </button>
                    </div>
                  {/each}
                </div>
                {#if running}<p class="hint"><Info size={12} /> Stop the server before installing a jar; installation is disabled while online.</p>{/if}
              {/if}
            </div>
          {/if}
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><History size={15} /> Plugin backups <span class="count-pill">{data.backups.length}</span></h2>
            <p class="sub">Recoverable jar snapshots created automatically before every install/remove/update; stored under <code>plugins/.mallard-plugin-backups</code> (bounded to 50 records).</p>
          </div>
        </div>
        {#if data.backups.length === 0}
          <div class="empty compact"><History size={17} /><div><strong>No plugin backups yet</strong><p>Install, update or remove a plugin and a backup record appears here with a one-click rollback.</p></div></div>
        {:else}
          <div class="list">
            {#each data.backups as backup (backup.id)}
              <article class="backup-row" class:restored={backup.restored_at}>
                <div class="backup-main">
                  <div class="backup-title">
                    <strong>{backup.summary || backup.operation}</strong>
                    <span class="pill">{backup.operation}</span>
                    {#if backup.restored_at}<span class="pill pill-ok"><Check size={11} /> Restored {relativeTime(backup.restored_at)}</span>{/if}
                  </div>
                  <div class="row-meta">
                    <span>{formatDateTime(backup.created_at)}</span>
                    <span class="sep">·</span>
                    <span class="mono">{backup.id}</span>
                    <span class="sep">·</span>
                    <span>{backup.affected.map((a) => `${a.existed ? 'restores' : 'removes'} ${a.filename}`).join(', ') || 'no files'}</span>
                  </div>
                </div>
                <div class="row-actions">
                  <button class="btn small" onclick={() => rollbackBackup(backup)} disabled={!canEdit || running || busy !== null} title={running ? 'Stop the server before rollback' : 'Restore affected jar files from this backup'}>
                    {#if busy === `rollback:${backup.id}`}<LoaderCircle size={12} class="spin" /> Rolling back…{:else}<RotateCcw size={12} /> Roll back{/if}
                  </button>
                </div>
              </article>
            {/each}
          </div>
        {/if}
      </section>

      <p class="footer-note">Plugin jars, worlds and backups are read from the server directory; Mallard never executes plugin code or fakes compatibility. Modrinth is an external third-party service. Plugin jar backups protect the jars changed by install/remove/update under <code>plugins/.mallard-plugin-backups</code>; world backups are zip archives stored in the backend backup directory, and a full server backup is still recommended before major changes.</p>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1120px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 14px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; flex: none; }
  .banner { display: flex; align-items: flex-start; gap: 7px; padding: 9px 11px; margin-bottom: 14px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); color: var(--text-soft); font-size: 12px; line-height: 1.5; }
  .banner :global(svg) { flex: none; margin-top: 2px; }
  .banner.info { border-color: color-mix(in srgb, var(--info) 28%, transparent); background: var(--info-soft); color: var(--info); }
  .banner.warn { border-color: color-mix(in srgb, var(--warning) 30%, transparent); background: color-mix(in srgb, var(--warning) 10%, transparent); }
  .banner.warn :global(svg) { color: var(--warning); }
  .banner code, .sub code, .desc code, .footer-note code { font-family: var(--font-mono); font-size: 10.5px; }
  .section { padding-bottom: 20px; margin-bottom: 18px; border-bottom: 1px solid var(--border); }
  .section:last-of-type { border-bottom: none; }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13.5px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  h3 { margin: 0; font-size: 12.5px; font-weight: 610; }
  .count-pill { padding: 1px 6px; border-radius: 999px; background: var(--surface-active); color: var(--muted); font-size: 10.5px; font-weight: 600; }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .list { display: grid; gap: 7px; }
  .row-card, .backup-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 10px 11px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
  .row-card.invalid { border-color: color-mix(in srgb, var(--danger) 35%, transparent); }
  .backup-row.restored { opacity: 0.82; }
  .row-main, .backup-main { min-width: 0; display: grid; gap: 4px; flex: 1; }
  .row-title, .backup-title { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
  .row-title strong, .backup-title strong { font-size: 12.5px; font-weight: 610; margin-right: 2px; }
  .row-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; color: var(--muted); font-size: 11px; line-height: 1.45; }
  .file, .vfile { color: var(--text-soft); font-size: 10.5px; overflow-wrap: anywhere; }
  .sep { color: var(--faint); }
  .desc { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .compat-detail { margin: 1px 0 0; color: var(--faint); font-size: 10.5px; line-height: 1.4; }
  .compat-detail.err { color: var(--danger); }
  .update-line { display: flex; align-items: flex-start; gap: 5px; margin: 2px 0 0; color: var(--warn); font-size: 10.5px; line-height: 1.45; }
  .update-line :global(svg) { flex: none; margin-top: 1px; }
  .updates-note { display: flex; align-items: flex-start; gap: 5px; margin: 0 0 8px; color: var(--muted); font-size: 11px; }
  .row-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 5px; flex: none; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .pill.tiny { padding: 0 4px; font-size: 9px; }
  .pill-danger { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 35%, transparent); background: var(--danger-soft); }
  .empty { display: flex; align-items: flex-start; gap: 9px; padding: 13px 12px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); font-size: 12px; line-height: 1.5; }
  .empty.compact { padding: 10px 11px; }
  .empty :global(svg) { flex: none; color: var(--faint); margin-top: 1px; }
  .empty strong { color: var(--text-soft); font-size: 12px; }
  .empty p { margin: 2px 0 0; }
  .table-wrap { border: 1px solid var(--border); border-radius: 8px; overflow-x: auto; background: var(--surface); }
  .world-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .world-table th { text-align: left; padding: 8px 10px; color: var(--faint); font-size: 10.5px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; border-bottom: 1px solid var(--border); white-space: nowrap; }
  .world-table td { padding: 7px 10px; border-bottom: 1px solid var(--border); color: var(--text-soft); white-space: nowrap; }
  .world-table tr:last-child td { border-bottom: none; }
  .world-table strong { font-weight: 590; }
  .world-table .mono { font-size: 10.5px; color: var(--muted); }
  .world-actions { display: flex; align-items: center; flex-wrap: nowrap; gap: 4px; }
  .world-actions .btn.small { height: 25px; padding: 0 7px; font-size: 11px; }
  .search-form { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
  .search-box { position: relative; display: flex; align-items: center; flex: 1; min-width: 220px; }
  .search-box :global(svg) { position: absolute; left: 9px; color: var(--faint); pointer-events: none; }
  .search-box input { width: 100%; height: 32px; padding: 0 10px 0 29px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); color: var(--text); font-size: 12.5px; outline: none; }
  .search-box input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .search-results { display: grid; gap: 6px; margin-bottom: 10px; }
  .result-card { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 9px 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
  .result-card.selected { border-color: var(--accent-border); box-shadow: 0 0 0 1px var(--accent-soft); }
  .result-main { min-width: 0; display: grid; gap: 4px; }
  .result-title { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; }
  .result-title strong { font-size: 12.5px; font-weight: 610; margin-right: 2px; }
  .versions-panel { border: 1px solid var(--border-strong); border-radius: 9px; background: var(--surface); padding: 11px 12px; }
  .versions-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 8px; }
  .version-list { display: grid; gap: 6px; }
  .version-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); }
  .version-main { display: grid; gap: 2px; min-width: 0; }
  .version-main strong { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 600; color: var(--text); }
  .version-main small { color: var(--muted); font-size: 10.5px; overflow-wrap: anywhere; }
  .hint { display: flex; align-items: flex-start; gap: 5px; margin: 9px 0 0; color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .hint :global(svg) { flex: none; margin-top: 1px; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; margin-bottom: 8px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .state { margin: 44px auto; max-width: 440px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 24px 0; color: var(--muted); font-size: 12.5px; }
  .footer-note { margin: 12px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head, .section-head { flex-direction: column; gap: 10px; }
    .row-card, .backup-row, .result-card, .version-row { flex-direction: column; }
    .row-actions { width: 100%; justify-content: flex-start; }
    .search-form { align-items: stretch; }
    .search-form .btn { width: 100%; justify-content: center; }
    .versions-panel { padding: 9px; }
  }
</style>
