<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    ArrowUpCircle,
    Info,
    LoaderCircle,
    LockKeyhole,
    RefreshCw,
    RotateCcw,
    Save,
    SlidersHorizontal
  } from '@lucide/svelte';
  import { apiV2, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { toast } from '../lib/ui.svelte';
  import type { ServerRow } from '../lib/types';

  let {
    me,
    server,
    serverId,
    onRefresh
  }: {
    me: { user: { superuser: boolean } };
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  interface ServerConfig {
    server_id: string;
    server_name: string;
    executable: string;
    log_path: string;
    execution_command: string;
    stop_command: string;
    server_ip: string;
    server_port: number;
    auto_start: boolean;
    auto_start_delay: number;
    crash_detection: boolean;
    show_status: boolean;
    count_players: boolean;
    update_watcher: boolean;
    shutdown_timeout: number;
    logs_delete_after: number;
    ignored_exits: string;
    executable_update_url: string;
    type: string;
    ping_mode?: string;
  }

  let original = $state<ServerConfig | null>(null);
  let form = $state<ServerConfig | null>(null);
  let loading = $state(true);
  let error = $state('');
  let saving = $state(false);
  let formError = $state('');
  let canEdit = $state(false);

  const displayName = $derived(form?.server_name ?? server?.name ?? 'Server');
  const dirty = $derived(Boolean(original && form && JSON.stringify(original) !== JSON.stringify(form)));

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      const data = await apiV2<ServerConfig>(`/servers/${serverId}/`);
      original = data;
      form = { ...data };
      canEdit = Boolean(me.user.superuser || server?.permissions?.config);
      error = '';
    } catch (err) {
      if (!original) error = err instanceof Error ? err.message : 'Could not load server configuration';
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    serverId;
    original = null;
    form = null;
    loading = true;
    load();
  });

  function reset() {
    if (original) form = { ...original };
    formError = '';
  }

  async function save(e: SubmitEvent) {
    e.preventDefault();
    if (!form || !original || saving) return;
    if (!canEdit) return;
    formError = '';
    const changes: Record<string, unknown> = {};
    for (const key of Object.keys(original) as (keyof ServerConfig)[]) {
      if (key === 'server_id' || key === 'type' || key === 'executable_update_url' || key === 'ping_mode') continue;
      if (JSON.stringify(form[key]) !== JSON.stringify(original[key])) {
        changes[key] = form[key];
      }
    }
    if (Object.keys(changes).length === 0) {
      toast('No changes to save', 'default');
      return;
    }
    if (typeof changes.server_port === 'number' && (changes.server_port < 1 || changes.server_port > 65535)) {
      formError = 'Port must be between 1 and 65535.';
      return;
    }
    if (typeof changes.auto_start_delay === 'number' && changes.auto_start_delay < 0) {
      formError = 'Autostart delay must be zero or positive.';
      return;
    }
    saving = true;
    try {
      await apiV2(`/servers/${serverId}/`, { method: 'PATCH', body: JSON.stringify(changes) });
      toast('Server configuration saved', 'success');
      await load(true);
      onRefresh();
    } catch (err) {
      formError = err instanceof ApiError ? err.message : 'Could not save server configuration';
    } finally {
      saving = false;
    }
  }
</script>

<svelte:head><title>{displayName} · Config · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Config</h1>
          <span class="pill">{displayName}</span>
          {#if form}<span class="pill">{form.type}</span>{/if}
          {#if !canEdit}<span class="pill pill-warn"><LockKeyhole size={12} /> Read only</span>{/if}
        </div>
        <p class="head-sub">Core server settings stored by Crafty · validated and authorized by the preserved server API</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Reload configuration" title="Reload"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => navigate(`/mallard/servers/${serverId}/update`)}><ArrowUpCircle size={12} /> Update center</button>
      </div>
    </header>

    {#if error && !form}
      <div class="state"><AlertTriangle size={20} /><h2>Could not load configuration</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !form}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading server configuration…</div>
    {:else if form && original}
      {#if !canEdit}
        <div class="banner warn"><LockKeyhole size={14} /><span>Your role does not have the Config permission on this server. Fields are visible read-only; the backend rejects updates for this account.</span></div>
      {/if}
      {#if dirty}
        <div class="banner info"><Info size={14} /><span>You have unsaved changes. Execution command and log path changes take effect the next time the server starts.</span></div>
      {/if}
      <form class="config-form" onsubmit={save}>
        <section class="section">
          <div class="section-head">
            <div><h2><SlidersHorizontal size={15} /> Identity &amp; launch</h2><p class="sub">Name, jar and Java launch command used by Crafty.</p></div>
          </div>
          <div class="grid two">
            <label class="field">
              <span>Server name</span>
              <input type="text" bind:value={form.server_name} disabled={!canEdit || saving} maxlength="64" />
            </label>
            <label class="field">
              <span>Executable file</span>
              <input type="text" class="mono" bind:value={form.executable} disabled={!canEdit || saving} spellcheck="false" />
            </label>
          </div>
          <label class="field">
            <span>Execution command</span>
            <input type="text" class="mono" bind:value={form.execution_command} disabled={!canEdit || saving} spellcheck="false" autocomplete="off" />
            <small>Applied on the next server start. Keep it to a single command line without shell redirection.</small>
          </label>
          <div class="grid two">
            <label class="field">
              <span>Log file path</span>
              <input type="text" class="mono" bind:value={form.log_path} disabled={!canEdit || saving} spellcheck="false" />
            </label>
            <label class="field">
              <span>Stop command</span>
              <input type="text" class="mono" bind:value={form.stop_command} disabled={!canEdit || saving} spellcheck="false" />
            </label>
          </div>
        </section>

        <section class="section">
          <div class="section-head">
            <div><h2><SlidersHorizontal size={15} /> Network &amp; lifecycle</h2><p class="sub">Monitoring target and automatic lifecycle behaviour.</p></div>
          </div>
          <div class="grid three">
            <label class="field">
              <span>Monitoring host</span>
              <input type="text" class="mono" bind:value={form.server_ip} disabled={!canEdit || saving} spellcheck="false" />
            </label>
            <label class="field">
              <span>Game / ping port</span>
              <input type="number" min="1" max="65535" bind:value={form.server_port} disabled={!canEdit || saving} />
            </label>
            <label class="field">
              <span>Shutdown timeout (seconds)</span>
              <input type="number" min="0" bind:value={form.shutdown_timeout} disabled={!canEdit || saving} />
            </label>
          </div>
          <div class="checks-grid">
            <label class="check"><input type="checkbox" bind:checked={form.auto_start} disabled={!canEdit || saving} /><span><strong>Autostart with Crafty</strong><small>Start this server when the panel starts.</small></span></label>
            <label class="check"><input type="checkbox" bind:checked={form.crash_detection} disabled={!canEdit || saving} /><span><strong>Crash detection</strong><small>Watch for unexpected stops and record crashes.</small></span></label>
            <label class="check"><input type="checkbox" bind:checked={form.show_status} disabled={!canEdit || saving} /><span><strong>Show status publicly</strong><small>Include this server in public status summaries.</small></span></label>
            <label class="check"><input type="checkbox" bind:checked={form.count_players} disabled={!canEdit || saving} /><span><strong>Count players</strong><small>Include player counts in status pings.</small></span></label>
            <label class="check"><input type="checkbox" bind:checked={form.update_watcher} disabled={!canEdit || saving} /><span><strong>Update watcher</strong><small>Check for newer server builds periodically.</small></span></label>
          </div>
          <div class="grid two">
            <label class="field">
              <span>Autostart delay (seconds)</span>
              <input type="number" min="0" bind:value={form.auto_start_delay} disabled={!canEdit || saving} />
            </label>
            <label class="field">
              <span>Delete rotated logs after (days, 0 = keep)</span>
              <input type="number" min="0" bind:value={form.logs_delete_after} disabled={!canEdit || saving} />
            </label>
          </div>
        </section>

        {#if formError}<div class="form-error" role="alert"><AlertTriangle size={14} /><span>{formError}</span></div>{/if}
        {#if canEdit}
          <div class="actions-bar">
            <button type="button" class="btn" onclick={reset} disabled={!dirty || saving}><RotateCcw size={13} /> Reset changes</button>
            <button type="submit" class="btn btn-primary" disabled={!dirty || saving}>
              {#if saving}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save configuration{/if}
            </button>
          </div>
        {/if}
      </form>
      <p class="footer-note">Executable update source, watcher scheduling and update application live in the <button class="inline-link" onclick={() => navigate(`/mallard/servers/${serverId}/update`)}>Update center</button>; the preserved Crafty page remains linked there. Actions performed here are recorded in Crafty's audit log.</p>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1050px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .banner { display: flex; align-items: flex-start; gap: 8px; padding: 9px 11px; border: 1px solid var(--border); border-radius: 8px; margin-bottom: 12px; font-size: 12px; line-height: 1.45; }
  .banner :global(svg) { flex: none; margin-top: 1px; }
  .banner.warn { background: var(--warn-soft); color: var(--warn); border-color: color-mix(in srgb, var(--warn) 30%, transparent); }
  .banner.info { background: var(--info-soft); color: var(--info); border-color: color-mix(in srgb, var(--info) 30%, transparent); }
  .section { padding-bottom: 20px; margin-bottom: 20px; border-bottom: 1px solid var(--border); }
  .section-head { margin-bottom: 12px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; }
  .config-form { display: block; }
  .grid { display: grid; gap: 12px; margin-bottom: 12px; }
  .grid.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .grid.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); margin-bottom: 12px; }
  .grid .field { margin-bottom: 0; }
  .field input { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field input:disabled { opacity: 0.6; }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .checks-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 4px 0 14px; }
  .check { display: flex; align-items: flex-start; gap: 8px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 7px; background: var(--surface); font-size: 12px; }
  .check input { margin-top: 2px; accent-color: var(--accent); }
  .check span { display: grid; gap: 1px; }
  .check strong { font-weight: 570; color: var(--text-soft); }
  .check small { color: var(--faint); font-size: 10.5px; line-height: 1.35; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; margin-bottom: 12px; }
  .actions-bar { display: flex; justify-content: flex-end; gap: 8px; }
  .footer-note { margin: 16px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  .inline-link { border: none; background: none; padding: 0; color: var(--accent-bright); font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
  .state { margin: 44px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .grid.two, .grid.three, .checks-grid { grid-template-columns: 1fr; }
  }
</style>
