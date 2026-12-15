<script lang="ts">
  import { onMount } from 'svelte';
  import { AlertTriangle, LockKeyhole, RefreshCw, Search, ScrollText, X } from '@lucide/svelte';
  import { apiV2, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import type { AuditEntry, MeData } from '../lib/types';

  let { me }: { me: MeData } = $props();

  let entries = $state<AuditEntry[]>([]);
  let loading = $state(true);
  let denied = $state(false);
  let error = $state('');
  let search = $state('');
  let serverFilter = $state('all');
  let actorFilter = $state('all');
  let visible = $state(120);

  async function load() {
    loading = true;
    try {
      entries = await apiV2<AuditEntry[]>('/crafty/logs/audit/');
      denied = false;
      error = '';
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 403) denied = true;
      else if (!entries.length) error = err instanceof ApiError ? err.message : 'Could not load audit log';
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    load();
  });

  const actors = $derived.by(() => {
    const set = new Set<string>();
    for (const e of entries) if (e.user_name) set.add(e.user_name);
    return [...set].sort((a, b) => a.localeCompare(b));
  });

  const serverNames = $derived.by(() => {
    const map = new Map<string, string>();
    for (const s of me.servers) map.set(s.id, s.name);
    return map;
  });

  const filtered = $derived.by(() => {
    const q = search.trim().toLowerCase();
    return entries.filter((e) => {
      if (serverFilter === 'panel') {
        if (e.server_id) return false;
      } else if (serverFilter !== 'all') {
        if (String(e.server_id ?? '') !== serverFilter) return false;
      }
      if (actorFilter !== 'all' && (e.user_name ?? '') !== actorFilter) return false;
      if (q) {
        const hay = `${e.log_msg ?? ''} ${e.user_name ?? ''} ${e.source_ip ?? ''} ${e.time ?? ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  });

  const shown = $derived(filtered.slice(0, visible));

  function serverLabel(e: AuditEntry): string {
    if (!e.server_id) return 'Panel';
    return serverNames.get(String(e.server_id)) ?? String(e.server_id);
  }

  function reset() {
    search = '';
    serverFilter = 'all';
    actorFilter = 'all';
    visible = 120;
  }
</script>

<svelte:head><title>Audit log · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Audit log</h1>
          <span class="pill">Superuser · {entries.length} entries</span>
        </div>
        <p class="head-sub">Actor, target, time, source IP and result recorded by Crafty, including Mallard commands, moderation, files, backups and access changes</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={load} aria-label="Refresh audit log" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => navigate('/mallard/settings')}>Back to Settings</button>
      </div>
    </header>

    {#if denied}
      <div class="state"><LockKeyhole size={22} /><h2>Superuser access required</h2><p>The audit log is limited to superuser accounts by Crafty's preserved audit endpoint.</p><button class="btn" onclick={() => navigate('/mallard/settings')}>Back to Settings</button></div>
    {:else if error && !entries.length}
      <div class="state"><AlertTriangle size={22} /><h2>Could not load audit log</h2><p>{error}</p><button class="btn" onclick={load}>Try again</button></div>
    {:else}
      <div class="toolbar">
        <div class="search-box">
          <Search size={13} />
          <input type="search" bind:value={search} placeholder="Search message, actor or IP…" aria-label="Search audit log" />
          {#if search}<button class="clear" onclick={() => (search = '')} aria-label="Clear search"><X size={12} /></button>{/if}
        </div>
        <select bind:value={serverFilter} aria-label="Filter by target">
          <option value="all">All targets</option>
          <option value="panel">Panel (no server)</option>
          {#each me.servers as srv (srv.id)}<option value={srv.id}>{srv.name}</option>{/each}
        </select>
        <select bind:value={actorFilter} aria-label="Filter by actor">
          <option value="all">All actors</option>
          {#each actors as actor (actor)}<option value={actor}>{actor}</option>{/each}
        </select>
        <button class="btn small" onclick={reset} disabled={!search && serverFilter === 'all' && actorFilter === 'all'}>Clear filters</button>
        <span class="result-count tabular">{filtered.length} match{filtered.length === 1 ? '' : 'es'}</span>
      </div>

      {#if loading && !entries.length}
        <div class="loading">Loading audit log…</div>
      {:else if filtered.length === 0}
        <div class="empty"><ScrollText size={22} /><h2>No matching audit entries</h2><p>New panel, server and Mallard actions appear here as soon as Crafty writes them to its audit log.</p></div>
      {:else}
        <div class="table-wrap scroll-thin">
          <table class="audit-table">
            <thead><tr><th>Time</th><th>Actor</th><th>Target</th><th>Action</th><th>Source IP</th></tr></thead>
            <tbody>
              {#each shown as e, i (i)}
                <tr>
                  <td class="time tabular">{e.time ?? '—'}</td>
                  <td class="actor">{e.user_name ?? (e.user_id !== null && e.user_id !== undefined ? `User #${e.user_id}` : 'system')}</td>
                  <td><span class="target" class:server={Boolean(e.server_id)}>{serverLabel(e)}</span></td>
                  <td class="msg">{e.log_msg ?? ''}</td>
                  <td class="ip mono">{e.source_ip ?? '—'}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
        {#if filtered.length > shown.length}
          <div class="more-row"><button class="btn" onclick={() => (visible += 150)}>Show 150 more ({filtered.length - shown.length} remaining)</button></div>
        {/if}
        <p class="footer-note">Audit entries are read from Crafty's preserved <code>logs/audit.log</code>; Mallard never stores credentials or webhook URLs in this view.</p>
      {/if}
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1200px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 14px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; padding: 9px 0 12px; border-top: 1px solid var(--border); }
  .search-box { position: relative; display: flex; align-items: center; width: 270px; }
  .search-box :global(svg) { position: absolute; left: 9px; color: var(--faint); pointer-events: none; }
  .search-box input { width: 100%; height: 30px; padding: 0 26px 0 27px; font-size: 12px; background: var(--bg-elevated); }
  .clear { position: absolute; right: 4px; width: 20px; height: 20px; display: inline-flex; align-items: center; justify-content: center; border: none; background: transparent; color: var(--muted); border-radius: 4px; }
  select { height: 30px; padding: 0 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); color: var(--text-soft); font-size: 12px; outline: none; max-width: 220px; }
  select:focus { border-color: var(--accent); }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .result-count { margin-left: auto; color: var(--faint); font-size: 11px; }
  .table-wrap { border: 1px solid var(--border); border-radius: 8px; background: var(--surface); overflow-x: auto; }
  .audit-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .audit-table th { text-align: left; padding: 8px 10px; color: var(--faint); font-size: 10.5px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; border-bottom: 1px solid var(--border); white-space: nowrap; }
  .audit-table td { padding: 7px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
  .audit-table tr:last-child td { border-bottom: none; }
  .audit-table tbody tr:hover td { background: var(--surface-hover); }
  .time { color: var(--muted); white-space: nowrap; font-size: 11px; }
  .actor { font-weight: 570; color: var(--text-soft); white-space: nowrap; }
  .target { display: inline-flex; padding: 1px 6px; border: 1px solid var(--border); border-radius: 4px; color: var(--muted); font-size: 10.5px; white-space: nowrap; max-width: 170px; overflow: hidden; text-overflow: ellipsis; }
  .target.server { color: var(--accent-bright); border-color: var(--accent-border); background: var(--accent-soft); }
  .msg { color: var(--text-soft); line-height: 1.45; min-width: 260px; overflow-wrap: anywhere; }
  .ip { color: var(--faint); font-size: 10.5px; white-space: nowrap; }
  .more-row { display: flex; justify-content: center; padding: 12px 0 0; }
  .empty { display: grid; justify-items: center; gap: 7px; padding: 46px 20px; border: 1px dashed var(--border-strong); border-radius: 9px; color: var(--muted); text-align: center; }
  .empty h2 { margin: 4px 0 0; font-size: 16px; color: var(--text); }
  .empty p { margin: 0; font-size: 12.5px; }
  .state { margin: 44px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin: 4px 0 0; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { padding: 36px 0; color: var(--muted); font-size: 13px; }
  .footer-note { margin: 14px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  .footer-note code { font-family: var(--font-mono); color: var(--muted); }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .search-box { width: 100%; }
    .result-count { width: 100%; margin-left: 0; }
  }
</style>
