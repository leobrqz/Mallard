<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import {
    AlertTriangle,
    ArrowUpCircle,
    Check,
    Clock3,
    ExternalLink,
    HardDriveDownload,
    Info,
    LoaderCircle,
    LockKeyhole,
    Power,
    PowerOff,
    RefreshCw,
    Save,
    Settings2,
    ShieldCheck,
    UploadCloud
  } from '@lucide/svelte';
  import { api, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { ServerRow, UpdateData } from '../lib/types';
  import { formatDateTime } from '../lib/format';

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let data = $state<UpdateData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let denied = $state(false);
  let saving = $state<string | null>(null);
  let formError = $state('');
  let customError = $state('');
  let pollTimer: number | null = null;
  let prevUpdating = false;

  let selectedCategory = $state('');
  let selectedType = $state('');
  let selectedVersion = $state('');
  let selectionTouched = $state(false);
  let customUrl = $state('');
  let customTouched = $state(false);

  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const canEdit = $derived(Boolean(data?.permissions.config));
  const activeCategory = $derived(data?.categories.find((c) => c.id === selectedCategory) ?? null);
  const activeType = $derived(activeCategory?.types.find((t) => t.id === selectedType) ?? null);
  const versionOptions = $derived(activeType?.versions ?? []);

  const selectionDirty = $derived.by(() => {
    if (!data) return false;
    if (data.selected) {
      return (
        data.selected.category !== selectedCategory ||
        data.selected.type !== selectedType ||
        data.selected.version !== selectedVersion
      );
    }
    return selectionTouched && Boolean(selectedCategory && selectedType && selectedVersion);
  });

  const customDirty = $derived.by(() => {
    if (!data || !data.superuser || data.update_url === null) return false;
    return customUrl.trim() !== (data.update_url ?? '').trim();
  });

  const statusLabel = $derived.by(() => {
    if (!data) return 'Loading';
    if (data.updating) return 'Updating…';
    if (data.update_available) return 'Update available';
    if (!data.has_update_url) return 'No update source';
    if (!data.update_watcher) return 'Watcher off';
    return 'Up to date';
  });

  const statusTone = $derived.by(() => {
    if (!data) return '';
    if (data.updating) return 'pill-info';
    if (data.update_available) return 'pill-warn';
    if (!data.has_update_url || !data.update_watcher) return '';
    return 'pill-ok';
  });

  function describeError(err: unknown): string {
    return err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Operation failed';
  }

  function syncSelection(d: UpdateData, force = false) {
    if (selectionTouched && !force) return;
    if (d.selected) {
      selectedCategory = d.selected.category;
      selectedType = d.selected.type;
      selectedVersion = d.selected.version;
      selectionTouched = false;
      return;
    }
    const categories = d.categories;
    if (!categories.length) {
      selectedCategory = '';
      selectedType = '';
      selectedVersion = '';
      return;
    }
    const cat = categories.find((c) => c.id === 'mc_java_servers') ?? categories[0];
    const type = cat.types.find((t) => t.id === 'paper') ?? cat.types[0];
    selectedCategory = cat.id;
    selectedType = type?.id ?? '';
    selectedVersion = type?.versions[0] ?? '';
    selectionTouched = false;
  }

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      const next = await api<UpdateData>(`/servers/${serverId}/update`);
      data = next;
      denied = false;
      error = '';
      syncSelection(next);
      if (!customTouched || next.update_url === customUrl) {
        customUrl = next.update_url ?? '';
        customTouched = false;
      }
      const wasUpdating = prevUpdating;
      prevUpdating = next.updating;
      if (wasUpdating && !next.updating) {
        toast('Update process finished — check server details and console', 'default');
        onRefresh();
      }
      if (next.updating) schedulePoll();
      else stopPoll();
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (!data && status === 403) denied = true;
      else if (!data) error = describeError(err);
    } finally {
      loading = false;
    }
  }

  function stopPoll() {
    if (pollTimer !== null) {
      window.clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function schedulePoll() {
    if (pollTimer !== null) return;
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, 2500);
  }

  $effect(() => {
    serverId;
    data = null;
    denied = false;
    error = '';
    selectionTouched = false;
    customTouched = false;
    stopPoll();
    load();
  });

  onMount(() => {
    const onVisible = () => {
      if (document.visibilityState === 'visible' && data) load(true);
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      document.removeEventListener('visibilitychange', onVisible);
      stopPoll();
    };
  });

  onDestroy(() => stopPoll());

  function onCategoryChange(e: Event) {
    const value = (e.target as HTMLSelectElement).value;
    selectedCategory = value;
    const cat = data?.categories.find((c) => c.id === value);
    const type = cat?.types.find((t) => t.id === 'paper') ?? cat?.types[0];
    selectedType = type?.id ?? '';
    selectedVersion = type?.versions[0] ?? '';
    selectionTouched = true;
    formError = '';
  }

  function onTypeChange(e: Event) {
    const value = (e.target as HTMLSelectElement).value;
    selectedType = value;
    const type = activeCategory?.types.find((t) => t.id === value);
    selectedVersion = type?.versions[0] ?? '';
    selectionTouched = true;
    formError = '';
  }

  function onVersionChange(e: Event) {
    selectedVersion = (e.target as HTMLSelectElement).value;
    selectionTouched = true;
    formError = '';
  }

  async function saveSelection(e: SubmitEvent) {
    e.preventDefault();
    if (saving || !data) return;
    formError = '';
    if (!selectedCategory || !selectedType || !selectedVersion) {
      formError = 'Choose a category, server type and version.';
      return;
    }
    saving = 'selection';
    try {
      await api<UpdateData>(`/servers/${serverId}/update`, {
        method: 'PATCH',
        body: JSON.stringify({
          category: selectedCategory,
          type: selectedType,
          version: selectedVersion
        })
      });
      toast(`Update source set to ${selectedType} ${selectedVersion}`, 'success');
      selectionTouched = false;
      await load(true);
    } catch (err) {
      formError = describeError(err);
    } finally {
      saving = null;
    }
  }

  async function toggleWatcher() {
    if (!data || saving) return;
    saving = 'watcher';
    try {
      await api<UpdateData>(`/servers/${serverId}/update`, {
        method: 'PATCH',
        body: JSON.stringify({ update_watcher: !data.update_watcher })
      });
      toast(`Update watcher ${!data.update_watcher ? 'enabled' : 'disabled'}`, 'success');
      await load(true);
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      saving = null;
    }
  }

  async function saveCustomUrl(e: SubmitEvent) {
    e.preventDefault();
    if (!data || saving || !data.superuser) return;
    customError = '';
    saving = 'custom';
    try {
      await api<UpdateData>(`/servers/${serverId}/update`, {
        method: 'PATCH',
        body: JSON.stringify({ executable_update_url: customUrl.trim() })
      });
      customTouched = false;
      toast(customUrl.trim() ? 'Custom update URL saved' : 'Custom update URL cleared', 'success');
      await load(true);
    } catch (err) {
      customError = describeError(err);
    } finally {
      saving = null;
    }
  }

  function applyUpdate() {
    if (!data || saving) return;
    if (!data.has_update_url) {
      toast('Choose a server build or set an update URL first', 'error');
      return;
    }
    if (!data.has_backup_policy) {
      toast('Add an enabled backup policy before applying updates', 'error');
      return;
    }
    const playersLine = data.running
      ? `Server is running with ${data.online} player${data.online === 1 ? '' : 's'} online — they will be disconnected while it stops.`
      : 'Server is currently stopped.';
    const targetName = displayName;
    requestConfirm({
      title: `Apply executable update to ${targetName}?`,
      body: 'Crafty first backs up the server with its default backup policy, stops the server if needed, downloads the update over HTTPS into the executable file, then restarts the server if it was running. Existing worlds and configs are preserved by the backup before replacement.',
      target: targetName,
      detail: `${playersLine} · Executable ${data.executable} · Source ${data.update_url_masked || 'configured'}`,
      confirmLabel: 'Back up & update',
      tone: 'danger',
      onConfirm: async () => {
        try {
          await api(`/servers/${serverId}/update/apply`, { method: 'POST' });
          toast('Update queued — backup, stop, download and restart are handled by Crafty', 'success');
          await load(true);
          schedulePoll();
          onRefresh();
        } catch (err) {
          toast(describeError(err), 'error');
          throw err;
        }
      }
    });
  }
</script>

<svelte:head><title>{displayName} · Update center · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Update center</h1>
          <span class="pill">{displayName}</span>
          {#if data}
            <span class="pill" class:pill-ok={statusTone === 'pill-ok'} class:pill-warn={statusTone === 'pill-warn'} class:pill-info={statusTone === 'pill-info'}>{statusLabel}</span>
          {/if}
        </div>
        <p class="head-sub">Executable update source, watcher schedule and controlled jar replacement · every change is authorized by the backend and recorded in Crafty's audit log</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh update state" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => navigate(`/mallard/servers/${serverId}/config`)}><Settings2 size={12} /> Server config</button>
        <button class="btn" onclick={() => window.location.assign(`/panel/server_update_center?id=${serverId}`)}><ExternalLink size={12} /> Legacy update center</button>
      </div>
    </header>

    {#if denied}
      <div class="state">
        <LockKeyhole size={22} />
        <h2>Update center restricted</h2>
        <p>Your role does not have the Config permission on this server. Ask an administrator to update your Crafty role to manage executable updates.</p>
        <button class="btn" onclick={() => navigate(`/mallard/servers/${serverId}/overview`)}>Back to overview</button>
      </div>
    {:else if error && !data}
      <div class="state">
        <AlertTriangle size={22} />
        <h2>Could not load update state</h2>
        <p>{error}</p>
        <button class="btn" onclick={() => load()}>Try again</button>
      </div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading update state…</div>
    {:else if data}
      {#if data.updating}
        <div class="banner info" role="status">
          <LoaderCircle size={14} class="spin" />
          <span><strong>Update in progress.</strong> Crafty is backing up, stopping, downloading and restarting this server if needed. This page refreshes automatically; live output appears in the Console and update completion is recorded in Crafty's audit log.</span>
        </div>
      {:else if data.update_available}
        <div class="banner warn" role="status">
          <ArrowUpCircle size={14} />
          <span><strong>A newer build is available</strong> at the configured source. Review the change and run a backup before applying. Applying replaces <code>{data.executable}</code> after Crafty's pre-update backup.</span>
        </div>
      {:else if !data.has_update_url}
        <div class="banner neutral">
          <Info size={14} />
          <span>No executable update source is configured. Choose a build below (Minecraft Java) or set a custom HTTPS URL as a superuser, then save. The update watcher cannot compare versions until a source is set.</span>
        </div>
      {/if}

      <div class="summary-grid">
        <section class="card">
          <div class="card-head">
            <h2><HardDriveDownload size={15} /> Executable</h2>
          </div>
          <dl class="facts">
            <div><dt>Server type</dt><dd><span class="pill">{data.server_type}</span></dd></div>
            <div><dt>Executable file</dt><dd class="mono">{data.executable || '—'}</dd></div>
            <div><dt>Update source</dt><dd class="mono">{data.update_url_masked || 'Not set'}</dd></div>
            <div>
              <dt>Availability</dt>
              <dd>
                {#if data.update_available}
                  <span class="pill pill-warn">Update available</span>
                {:else if data.update_watcher && data.has_update_url}
                  <span class="pill pill-ok"><Check size={11} /> Up to date</span>
                {:else}
                  <span class="pill">Not monitored</span>
                {/if}
              </dd>
            </div>
            <div><dt>Next scheduled check</dt><dd>{data.next_check ? formatDateTime(data.next_check) : data.update_watcher ? 'Scheduled after watcher setup' : 'Watcher disabled'}</dd></div>
            <div><dt>Server state</dt><dd>{data.running ? `Running · ${data.online} player${data.online === 1 ? '' : 's'} online` : 'Stopped'}</dd></div>
            <div><dt>Pre-update backup policy</dt><dd>{data.has_backup_policy ? 'Ready' : 'Missing — add a backup policy'}</dd></div>
          </dl>
          <div class="card-actions">
            <button class="btn" onclick={toggleWatcher} disabled={!canEdit || saving !== null || data.updating} title={canEdit ? 'Toggle periodic update checks' : 'Requires the Config permission'}>
              {#if saving === 'watcher'}<LoaderCircle size={13} class="spin" /> Saving…{:else if data.update_watcher}<PowerOff size={13} /> Disable watcher{:else}<Power size={13} /> Enable watcher{/if}
            </button>
            <button class="btn btn-primary" onclick={applyUpdate} disabled={!canEdit || saving !== null || data.updating || !data.has_update_url || !data.has_backup_policy}>
              {#if data.updating}<LoaderCircle size={13} class="spin" /> Updating…{:else}<UploadCloud size={13} /> Apply update{/if}
            </button>
          </div>
          {#if !canEdit}
            <p class="hint"><LockKeyhole size={12} /> Your role has read-only access to update settings; mutations are rejected by the backend.</p>
          {:else if !data.has_update_url}
            <p class="hint"><Info size={12} /> Apply is disabled until an update source is saved below.</p>
          {:else if !data.has_backup_policy}
            <p class="hint"><AlertTriangle size={12} /> Apply is disabled because Crafty requires an enabled backup policy before updating.</p>
          {:else}
            <p class="hint"><Info size={12} /> Applying queues Crafty's normal executable update action: audit-logged, backed up first, server stopped if running and restarted afterwards when it was running.</p>
          {/if}
        </section>

        <section class="card">
          <div class="card-head">
            <h2><ShieldCheck size={15} /> Update workflow</h2>
          </div>
          <ol class="steps">
            <li><span class="step-num">1</span><div><strong>Backup first</strong><small>Crafty runs the server's default backup policy. If that backup fails, the update is canceled.</small></div></li>
            <li><span class="step-num">2</span><div><strong>Stop safely</strong><small>If the server is running it receives the configured stop command and players are disconnected.</small></div></li>
            <li><span class="step-num">3</span><div><strong>Download over HTTPS</strong><small>The selected update URL is downloaded into <span class="mono">{data.executable}</span>; Crafty verifies and replaces the jar file.</small></div></li>
            <li><span class="step-num">4</span><div><strong>Restart and recheck</strong><small>If the server was running it starts again, then Crafty checks the remote <span class="mono">.sha256</span> against the installed jar.</small></div></li>
          </ol>
          <p class="hint"><Clock3 size={12} /> Cache last refreshed: {data.cache_last_refreshed ?? 'unknown — refresh in the legacy update center if needed'}.</p>
        </section>
      </div>

      {#if data.server_type === 'minecraft-java'}
        <section class="card wide-card">
          <div class="card-head">
            <div>
              <h2><ArrowUpCircle size={15} /> Update source</h2>
              <p class="sub">Choose a build from Crafty's cached server jar catalogue. Saving updates only the stored source URL — the installed jar changes when you apply the update.</p>
            </div>
            {#if data.selected}
              <span class="pill pill-ok"><Check size={11} /> {data.selected.type} {data.selected.version}</span>
            {:else if data.has_update_url}
              <span class="pill">Custom or unmatched source</span>
            {:else}
              <span class="pill">No source saved</span>
            {/if}
          </div>
          {#if data.categories.length === 0}
            <div class="empty-inline">
              <Info size={15} />
              <div>
                <strong>No cached server builds available</strong>
                <p>The local jar cache is empty or unreadable. Open the <button class="inline-link" onclick={() => window.location.assign(`/panel/server_update_center?id=${serverId}`)}>legacy update center</button> to refresh the jar cache, then reload this page.</p>
              </div>
            </div>
          {:else}
            <form class="source-form" onsubmit={saveSelection}>
              <div class="select-grid">
                <label class="field">
                  <span>Category</span>
                  <select value={selectedCategory} onchange={onCategoryChange} disabled={!canEdit || saving !== null || data.updating}>
                    {#each data.categories as cat (cat.id)}
                      <option value={cat.id}>{cat.label}</option>
                    {/each}
                  </select>
                </label>
                <label class="field">
                  <span>Server software</span>
                  <select value={selectedType} onchange={onTypeChange} disabled={!canEdit || saving !== null || data.updating || !activeCategory}>
                    {#each activeCategory?.types ?? [] as type (type.id)}
                      <option value={type.id}>{type.id} ({type.count})</option>
                    {/each}
                  </select>
                </label>
                <label class="field">
                  <span>Version</span>
                  <select value={selectedVersion} onchange={onVersionChange} disabled={!canEdit || saving !== null || data.updating || !versionOptions.length}>
                    {#each versionOptions as version (version)}
                      <option value={version}>{version}</option>
                    {/each}
                  </select>
                </label>
              </div>
              {#if formError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{formError}</span></div>{/if}
              <div class="source-actions">
                <div class="source-note">
                  {#if data.selected}
                    <span>Currently saved: <strong>{data.selected.category}</strong> / <strong>{data.selected.type}</strong> / <strong>{data.selected.version}</strong></span>
                  {:else if data.has_update_url}
                    <span>Currently saved source is not in the local catalogue (<span class="mono">{data.update_url_masked}</span>).</span>
                  {:else}
                    <span>No build saved yet. Pick one and save, then Apply update when ready.</span>
                  {/if}
                </div>
                <button type="submit" class="btn btn-primary" disabled={!canEdit || !selectionDirty || saving !== null || data.updating}>
                  {#if saving === 'selection'}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save update source{/if}
                </button>
              </div>
            </form>
          {/if}
        </section>
      {:else}
        <section class="card wide-card">
          <div class="card-head"><h2><Info size={15} /> Update source selection</h2></div>
          <p class="sub">Build selection from the Minecraft Java jar catalogue applies to <code>minecraft-java</code> servers. This server type is <code>{data.server_type}</code>: the update watcher toggle and Apply update still use Crafty's executable update pipeline, and the preserved Update Center remains available for type-specific steps.</p>
        </section>
      {/if}

      <section class="card wide-card">
        <div class="card-head">
          <div>
            <h2><Settings2 size={15} /> Advanced: custom update URL</h2>
            <p class="sub">Only superusers can override the update URL. It must be HTTPS; Crafty checks <span class="mono">&lt;url&gt;.sha256</span> when monitoring and downloads the URL when applying.</p>
          </div>
          {#if !data.superuser}<span class="pill"><LockKeyhole size={11} /> Superuser only</span>{/if}
        </div>
        {#if data.superuser}
          <form class="custom-form" onsubmit={saveCustomUrl}>
            <label class="field">
              <span>Custom HTTPS update URL</span>
              <input
                type="text"
                class="mono"
                bind:value={customUrl}
                oninput={() => { customTouched = true; customError = ''; }}
                placeholder="https://example.com/path/server.jar"
                disabled={saving !== null || data.updating}
                spellcheck="false"
                autocomplete="off"
              />
              <small>Current stored source: <span class="mono">{data.update_url_masked || 'Not set'}</span>. The full URL is only returned to superusers. Leave empty and save to clear it.</small>
            </label>
            {#if customError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{customError}</span></div>{/if}
            <div class="source-actions">
              <p class="hint"><Info size={12} /> Saving a custom URL marks the source as custom; selecting a cached build below or above replaces it.</p>
              <button type="submit" class="btn" disabled={!customDirty || saving !== null || data.updating}>
                {#if saving === 'custom'}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save custom URL{/if}
              </button>
            </div>
          </form>
        {:else}
          <p class="hint"><LockKeyhole size={12} /> Current stored source: <span class="mono">{data.update_url_masked || 'Not set'}</span>. Ask a superuser to change custom URLs.</p>
        {/if}
      </section>

      <p class="footer-note">Update checks compare the remote <code>.sha256</code> with the local executable using Crafty's update manager. Mallard does not download or replace jars itself: choosing Apply queues Crafty's preserved <code>update_executable</code> workflow after confirmation. The legacy page remains available for workflows outside this slice.</p>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1080px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 14px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; flex: none; }
  .banner { display: flex; align-items: flex-start; gap: 7px; padding: 9px 11px; margin-bottom: 13px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); color: var(--text-soft); font-size: 12px; line-height: 1.5; }
  .banner :global(svg) { flex: none; margin-top: 2px; }
  .banner.warn { border-color: color-mix(in srgb, var(--warning) 30%, transparent); background: color-mix(in srgb, var(--warning) 10%, transparent); color: var(--text-soft); }
  .banner.warn :global(svg) { color: var(--warning); }
  .banner.info { border-color: color-mix(in srgb, var(--info) 28%, transparent); background: var(--info-soft); color: var(--info); }
  .banner.neutral { border-color: var(--border); background: var(--bg-elevated); color: var(--muted); }
  .banner code, .hint code, .footer-note code, p.sub code { font-family: var(--font-mono); font-size: 10.5px; color: var(--muted); }
  .summary-grid { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 12px; margin-bottom: 12px; }
  .card { padding: 13px 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); margin-bottom: 12px; }
  .summary-grid .card { margin-bottom: 0; }
  .card.wide-card { margin-bottom: 12px; }
  .card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 9px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13.5px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.5; }
  .facts { margin: 0; display: grid; gap: 7px; }
  .facts > div { display: grid; grid-template-columns: 150px minmax(0, 1fr); align-items: center; gap: 10px; font-size: 12px; }
  .facts dt { color: var(--muted); }
  .facts dd { margin: 0; color: var(--text-soft); min-width: 0; overflow-wrap: anywhere; }
  .facts dd.mono { font-size: 11px; }
  .card-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 7px; margin-top: 12px; padding-top: 11px; border-top: 1px solid var(--border); }
  .hint { display: flex; align-items: flex-start; gap: 5px; margin: 9px 0 0; color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .hint :global(svg) { flex: none; margin-top: 1px; }
  .steps { list-style: none; margin: 0; padding: 0; display: grid; gap: 9px; }
  .steps li { display: flex; align-items: flex-start; gap: 9px; }
  .step-num { width: 20px; height: 20px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; background: var(--accent-soft); border: 1px solid var(--accent-border); color: var(--accent-bright); font-size: 10.5px; font-weight: 650; }
  .steps div { display: grid; gap: 1px; }
  .steps strong { font-size: 12px; font-weight: 580; color: var(--text-soft); }
  .steps small { color: var(--muted); font-size: 11px; line-height: 1.45; }
  .source-form, .custom-form { display: grid; gap: 10px; }
  .select-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field select, .field input { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input { padding: 0 10px; }
  .field select:focus, .field input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field input:disabled, .field select:disabled { opacity: 0.6; }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.45; }
  .source-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .source-note { color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .source-note strong { color: var(--text-soft); font-weight: 580; }
  .empty-inline { display: flex; align-items: flex-start; gap: 8px; padding: 10px 11px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); font-size: 12px; line-height: 1.5; }
  .empty-inline strong { color: var(--text-soft); }
  .empty-inline p { margin: 3px 0 0; }
  .inline-link { border: none; background: none; padding: 0; color: var(--accent-bright); font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .state { margin: 44px auto; max-width: 440px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  .footer-note { margin: 14px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  @media (max-width: 820px) {
    .summary-grid { grid-template-columns: 1fr; }
    .select-grid { grid-template-columns: 1fr; }
  }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .facts > div { grid-template-columns: 125px minmax(0, 1fr); }
    .card-actions .btn { flex: 1; justify-content: center; }
  }
</style>
