<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    Archive,
    ArrowDownToLine,
    Check,
    Clock3,
    ExternalLink,
    History,
    Info,
    LoaderCircle,
    LockKeyhole,
    Pencil,
    Plus,
    RefreshCw,
    RotateCcw,
    Save,
    ShieldAlert,
    Trash2,
    X
  } from '@lucide/svelte';
  import { api, apiV2, ApiError } from '../lib/api';
  import { toast, requestConfirm, ui } from '../lib/ui.svelte';
  import type { BackupPolicy, BackupsData, ServerRow } from '../lib/types';
  import { formatDateTime, relativeTime } from '../lib/format';

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let data = $state<BackupsData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let denied = $state(false);
  let runningPolicy = $state<string | null>(null);
  let restoring = $state<string | null>(null);
  let pollTimer: number | null = null;
  let watchTimer: number | null = null;

  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const totalFiles = $derived((data?.policies ?? []).reduce((n, p) => n + p.files.length, 0));

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<BackupsData>(`/servers/${serverId}/backups`);
      denied = false;
      error = '';
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (!data && status === 403) denied = true;
      else if (!data) error = err instanceof Error ? err.message : 'Could not load backups';
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    serverId;
    data = null;
    denied = false;
    load();
  });

  function stopWatch() {
    if (watchTimer) {
      window.clearInterval(watchTimer);
      watchTimer = null;
    }
    runningPolicy = null;
  }

  function waitForNewArchive(policyId: string, before: Set<string>, label: string) {
    stopWatch();
    runningPolicy = policyId;
    const started = Date.now();
    watchTimer = window.setInterval(async () => {
      try {
        const next = await api<BackupsData>(`/servers/${serverId}/backups`);
        data = next;
        const policy = next.policies.find((p) => p.id === policyId);
        const newest = policy?.files[0];
        if (policy?.status === 'Failed') {
          stopWatch();
          toast(`Backup failed: ${policy.message || 'see Crafty logs'}`, 'error');
          return;
        }
        if (newest && !before.has(newest.name)) {
          stopWatch();
          toast(`Backup created · ${newest.name}`, 'success');
          onRefresh();
          return;
        }
        if (Date.now() - started > 90000) {
          stopWatch();
          toast(`Backup for ${label} is taking longer than expected — check the Console or Crafty logs`, 'default');
        }
      } catch {
        // keep polling; transient errors do not cancel the operation
      }
    }, 1500);
  }

  function runBackup(policy: BackupPolicy) {
    if (runningPolicy || restoring) return;
    const before = new Set(policy.files.map((f) => f.name));
    requestConfirm({
      title: `Run ${policy.name}?`,
      body:
        'Crafty will archive the server directory now using this policy. The archive appears below as soon as it is written.',
      target: displayName,
      detail: `Policy · ${policy.name} · ${policy.type === 'snapshot' ? 'Snapshot vault' : 'Zip archive'}${policy.shutdown ? ' · stops server during backup' : ''}${policy.max_backups > 0 ? ` · keeps ${policy.max_backups}` : ''}`,
      confirmLabel: 'Run backup',
      onConfirm: async () => {
        await api(`/servers/${serverId}/backups/${policy.id}/run`, { method: 'POST' });
        toast(`Backup queued · ${policy.name}`, 'success');
        waitForNewArchive(policy.id, before, policy.name);
      }
    });
  }

  function restoreArchive(policy: BackupPolicy, filename: string) {
    if (restoring || runningPolicy) return;
    if (data?.running) {
      toast('Stop the server before restoring a backup', 'error');
      return;
    }
    requestConfirm({
      title: `Restore ${filename}?`,
      body:
        'The server directory will be replaced with the contents of this archive. Stop any players first; this cannot be undone unless you keep another backup.',
      target: displayName,
      detail: `Policy · ${policy.name} · Archive ${filename}`,
      confirmLabel: 'Restore archive',
      tone: 'danger',
      onConfirm: async () => {
        restoring = `${policy.id}:${filename}`;
        try {
          await api(`/servers/${serverId}/backups/${policy.id}/restore`, {
            method: 'POST',
            body: JSON.stringify({ filename })
          });
          toast(`Restore queued · ${filename}`, 'success');
          ui.confirm = null;
          setTimeout(() => {
            load(true);
            onRefresh();
          }, 2500);
          setTimeout(() => {
            restoring = null;
          }, 6000);
        } catch (err) {
          restoring = null;
          throw err;
        }
      }
    });
  }

  onMount(() => {
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible' && !runningPolicy) load(true);
    }, 8000);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
      stopWatch();
    };
  });

  function downloadUrl(policyId: string, filename: string) {
    return `/api/v2/servers/${serverId}/backups/backup/${policyId}/download/${encodeURIComponent(filename)}`;
  }

  let policyModal = $state(false);
  let editingPolicyId = $state<string | null>(null);
  let policySaving = $state(false);
  let policyError = $state('');
  let policyForm = $state({ backup_name: '', max_backups: 0, compress: false, shutdown: false, before: '', after: '' });

  function openPolicyEdit(policy: BackupPolicy) {
    editingPolicyId = policy.id;
    policyForm = {
      backup_name: policy.name,
      max_backups: policy.max_backups,
      compress: policy.compress,
      shutdown: policy.shutdown,
      before: policy.before ?? '',
      after: policy.after ?? ''
    };
    policyError = '';
    policyModal = true;
  }

  function closePolicyModal() {
    if (!policySaving) policyModal = false;
  }

  async function savePolicy(e: SubmitEvent) {
    e.preventDefault();
    if (policySaving || !editingPolicyId) return;
    policyError = '';
    if (policyForm.backup_name.trim().length < 3) {
      policyError = 'Backup policy name must be at least 3 characters.';
      return;
    }
    if (!Number.isInteger(Number(policyForm.max_backups)) || Number(policyForm.max_backups) < 0) {
      policyError = 'Max backups must be zero (keep all) or a positive whole number.';
      return;
    }
    policySaving = true;
    try {
      await apiV2(`/servers/${serverId}/backups/backup/${editingPolicyId}/`, {
        method: 'PATCH',
        body: JSON.stringify({
          backup_name: policyForm.backup_name.trim(),
          max_backups: Number(policyForm.max_backups),
          compress: policyForm.compress,
          shutdown: policyForm.shutdown,
          before: policyForm.before.trim(),
          after: policyForm.after.trim()
        })
      });
      toast('Backup policy updated', 'success');
      policyModal = false;
      await load(true);
      onRefresh();
    } catch (err) {
      policyError = err instanceof ApiError ? err.message : 'Could not update backup policy';
    } finally {
      policySaving = false;
    }
  }

  let createModal = $state(false);
  let createSaving = $state(false);
  let createError = $state('');
  let createForm = $state({
    backup_name: '',
    backup_type: 'zip_vault',
    max_backups: 0,
    compress: false,
    shutdown: false,
    before: '',
    after: '',
    excluded_dirs: ''
  });

  function openCreateModal() {
    createForm = {
      backup_name: '',
      backup_type: 'zip_vault',
      max_backups: 0,
      compress: false,
      shutdown: false,
      before: '',
      after: '',
      excluded_dirs: ''
    };
    createError = '';
    createModal = true;
  }

  function closeCreateModal() {
    if (!createSaving) createModal = false;
  }

  async function saveCreatePolicy(e: SubmitEvent) {
    e.preventDefault();
    if (createSaving) return;
    createError = '';
    if (createForm.backup_name.trim().length < 3) {
      createError = 'Backup policy name must be at least 3 characters.';
      return;
    }
    if (!Number.isInteger(Number(createForm.max_backups)) || Number(createForm.max_backups) < 0) {
      createError = 'Max backups must be zero (keep all) or a positive whole number.';
      return;
    }
    const excluded = createForm.excluded_dirs
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean);
    createSaving = true;
    try {
      await api(`/servers/${serverId}/backups`, {
        method: 'POST',
        body: JSON.stringify({
          backup_name: createForm.backup_name.trim(),
          backup_type: createForm.backup_type,
          max_backups: Number(createForm.max_backups),
          compress: createForm.compress,
          shutdown: createForm.shutdown,
          before: createForm.before.trim(),
          after: createForm.after.trim(),
          excluded_dirs: excluded
        })
      });
      toast(`Created backup policy ${createForm.backup_name.trim()}`, 'success');
      createModal = false;
      await load(true);
      onRefresh();
    } catch (err) {
      createError = err instanceof ApiError ? err.message : 'Could not create backup policy';
    } finally {
      createSaving = false;
    }
  }

  function removePolicy(policy: BackupPolicy) {
    if (runningPolicy !== null || restoring !== null || policy.default) return;
    requestConfirm({
      title: `Delete backup policy ${policy.name}?`,
      body: 'The policy is removed from Crafty and any schedule task linked to this policy is removed too. Existing archive files stay on disk; this cannot be undone from Mallard.',
      target: displayName,
      detail: `${policy.name} · ${policy.files.length} archive${policy.files.length === 1 ? '' : 's'} · ${policy.type === 'snapshot' ? 'Snapshot vault' : 'Zip archive'}`,
      confirmLabel: 'Delete policy',
      tone: 'danger',
      onConfirm: async () => {
        await api(`/servers/${serverId}/backups/${policy.id}`, { method: 'DELETE' });
        toast(`Deleted backup policy ${policy.name}`, 'success');
        await load(true);
        onRefresh();
      }
    });
  }
</script>

<svelte:head><title>{displayName} · Backups · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Backups</h1>
          <span class="pill">{displayName}</span>
          <span class="pill" class:pill-ok={data?.running} class:pill-warn={data ? !data.running : false}>
            {data?.running ? 'Server online' : 'Server offline'}
          </span>
        </div>
        <p class="head-sub">Real backup policies and archives managed by Crafty · {totalFiles} archive{totalFiles === 1 ? '' : 's'} recorded</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh backups" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn btn-primary" onclick={openCreateModal} disabled={!data?.permissions.backup || runningPolicy !== null || restoring !== null} title="Create a backup policy">
          <Plus size={12} /> New policy
        </button>
        <button class="btn" onclick={() => window.location.assign(`/panel/server_backup?id=${serverId}`)}>
          Legacy backup settings <ExternalLink size={12} />
        </button>
      </div>
    </header>

    {#if denied}
      <div class="state">
        <LockKeyhole size={20} />
        <h2>Backup access restricted</h2>
        <p>Your role does not have the Backup permission on this server. Ask an administrator to update your Crafty role.</p>
      </div>
    {:else if error && !data}
      <div class="state">
        <AlertTriangle size={20} />
        <h2>Could not load backups</h2>
        <p>{error}</p>
        <button class="btn" onclick={() => load()}>Try again</button>
      </div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading backup policies…</div>
    {:else if data}
      {#if runningPolicy}
        <div class="banner info" role="status">
          <LoaderCircle size={14} class="spin" />
          <span>Backup in progress for {data.policies.find((p) => p.id === runningPolicy)?.name ?? 'policy'} — the new archive will appear automatically.</span>
        </div>
      {:else if restoring}
        <div class="banner warn" role="status">
          <History size={14} />
          <span>Restore queued. Crafty is replacing the server directory; keep the server stopped until files settle, then start it from Overview.</span>
        </div>
      {/if}

      {#if data.policies.length === 0}
        <div class="state">
          <Archive size={20} />
          <h2>No backup policies configured</h2>
          <p>Create a backup policy to define retention, compression and optional before/after console commands. Crafty will store archives under its backup directory.</p>
          <div class="state-actions">
            <button class="btn btn-primary" onclick={openCreateModal}><Plus size={13} /> Create backup policy</button>
            <button class="btn" onclick={() => window.location.assign(`/panel/server_backup?id=${serverId}`)}>Open Crafty backup settings</button>
          </div>
        </div>
      {:else}
        {#each data.policies as policy (policy.id)}
          <section class="policy">
            <div class="policy-head">
              <div class="policy-title">
                <h2><Archive size={15} /> {policy.name}</h2>
                <div class="policy-pills">
                  {#if policy.default}<span class="pill pill-info">Default</span>{/if}
                  <span class="pill">{policy.type === 'snapshot' ? 'Snapshot vault' : 'Zip archive'}</span>
                  {#if policy.compress}<span class="pill">Compressed</span>{/if}
                  {#if policy.shutdown}<span class="pill pill-warn">Stops server</span>{/if}
                  <span class="pill">Keeps {policy.max_backups > 0 ? policy.max_backups : 'all'}</span>
                  {#if policy.status === 'Failed'}
                    <span class="pill pill-danger">Last run failed</span>
                  {:else}
                    <span class="pill pill-ok">Ready</span>
                  {/if}
                </div>
              </div>
              <div class="policy-actions">
                <button class="btn" onclick={() => openPolicyEdit(policy)} disabled={runningPolicy !== null || restoring !== null || !data?.permissions.backup} title="Edit backup policy">
                  <Pencil size={13} /> Edit policy
                </button>
                {#if !policy.default}
                  <button class="btn btn-danger" onclick={() => removePolicy(policy)} disabled={runningPolicy !== null || restoring !== null || !data?.permissions.backup} title="Delete backup policy">
                    <Trash2 size={13} /> Delete
                  </button>
                {/if}
                <button
                  class="btn btn-primary"
                  onclick={() => runBackup(policy)}
                  disabled={runningPolicy !== null || restoring !== null || !data?.permissions.backup}
                >
                  {#if runningPolicy === policy.id}<LoaderCircle size={13} class="spin" /> Archiving…{:else}<Archive size={13} /> Run backup{/if}
                </button>
              </div>
            </div>
            {#if policy.status === 'Failed' && policy.message}
              <div class="banner danger"><AlertTriangle size={14} /><span>Last backup failed: {policy.message}</span></div>
            {/if}
            {#if policy.files.length === 0}
              <div class="empty-row">
                <Clock3 size={15} />
                <span>No archives in this policy yet. Run a backup to create the first recovery point.</span>
              </div>
            {:else}
              <div class="table-wrap scroll-thin">
                <table class="backup-table">
                  <thead>
                    <tr><th>Archive</th><th>Size</th><th>Created</th><th class="right">Actions</th></tr>
                  </thead>
                  <tbody>
                    {#each policy.files as file, idx (file.name)}
                      <tr>
                        <td class="mono archive-name">{file.name}</td>
                        <td class="tabular size-cell">{file.size || '—'}</td>
                        <td class="date-cell">
                          {formatDateTime(file.modified_at)}
                          {#if idx === 0}<span class="latest-tag">Latest</span>{/if}
                          <span class="rel">{file.modified_at ? relativeTime(file.modified_at) : ''}</span>
                        </td>
                        <td class="actions-cell">
                          <a class="btn small" href={downloadUrl(policy.id, file.name)} target="_blank" rel="noopener">
                            <ArrowDownToLine size={12} /> Download
                          </a>
                          {#if restoring === `${policy.id}:${file.name}`}
                            <button class="btn small" disabled><LoaderCircle size={12} class="spin" /> Restoring…</button>
                          {:else}
                            <button
                              class="btn small btn-danger"
                              onclick={() => restoreArchive(policy, file.name)}
                              disabled={data.running || runningPolicy !== null || restoring !== null}
                              title={data.running ? 'Stop the server before restoring a backup' : 'Replace the server directory with this archive'}
                            >
                              <RotateCcw size={12} /> Restore
                            </button>
                          {/if}
                        </td>
                      </tr>
                    {/each}
                  </tbody>
                </table>
              </div>
              {#if data.running}
                <p class="restore-note"><ShieldAlert size={12} /> Restore is disabled while the server is running. Stop it from Overview first — backups can still run while it is online.</p>
              {:else}
                <p class="restore-note"><Check size={12} /> Server is stopped: a restore can replace the server directory. Download archives for off-host copies.</p>
              {/if}
            {/if}
          </section>
        {/each}
      {/if}
    {/if}
  </div>
</div>

{#if policyModal}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closePolicyModal(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="policy-modal-title">
      <div class="modal-head">
        <div><h2 id="policy-modal-title">Edit backup policy</h2><p>{displayName} · stored by Crafty's backup engine</p></div>
        <button class="icon-btn" onclick={closePolicyModal} disabled={policySaving} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body" onsubmit={savePolicy}>
        <label class="field"><span>Policy name</span><input type="text" maxlength="64" bind:value={policyForm.backup_name} disabled={policySaving} /></label>
        <div class="field-row">
          <label class="field"><span>Max backups (0 = keep all)</span><input type="number" min="0" max="10000" bind:value={policyForm.max_backups} disabled={policySaving} /></label>
          <label class="field"><span>Type</span><input type="text" value={data?.policies.find((p) => p.id === editingPolicyId)?.type === 'snapshot' ? 'Snapshot vault' : 'Zip archive'} disabled /></label>
        </div>
        <div class="check-row"><input type="checkbox" bind:checked={policyForm.compress} disabled={policySaving} /><span><strong>Compress archive</strong><small>Use Crafty's compressed backup writing.</small></span></div>
        <div class="check-row"><input type="checkbox" bind:checked={policyForm.shutdown} disabled={policySaving} /><span><strong>Stop server during backup</strong><small>Crafty stops the server before archiving and restarts it afterwards if it was running.</small></span></div>
        <label class="field"><span>Before backup command (optional)</span><input type="text" class="mono" maxlength="512" bind:value={policyForm.before} placeholder="say Backup starting" disabled={policySaving} spellcheck="false" /><small>Single Crafty console command sent 5 seconds before the backup starts.</small></label>
        <label class="field"><span>After backup command (optional)</span><input type="text" class="mono" maxlength="512" bind:value={policyForm.after} placeholder="say Backup complete" disabled={policySaving} spellcheck="false" /></label>
        <p class="hint"><Info size={12} /> Backup location and archive type are preserved from the existing policy. Non-default policies can be deleted from the policy actions; the default policy can only be edited.</p>
        {#if policyError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{policyError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closePolicyModal} disabled={policySaving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={policySaving}>{#if policySaving}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save policy{/if}</button>
        </div>
      </form>
    </div>
  </div>
{/if}

{#if createModal}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closeCreateModal(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="create-policy-title">
      <div class="modal-head">
        <div><h2 id="create-policy-title">New backup policy</h2><p>{displayName} · stored by Crafty's backup engine</p></div>
        <button class="icon-btn" onclick={closeCreateModal} disabled={createSaving} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body" onsubmit={saveCreatePolicy}>
        <label class="field"><span>Policy name</span><input type="text" maxlength="64" bind:value={createForm.backup_name} placeholder="Nightly world" disabled={createSaving} /></label>
        <div class="field-row">
          <label class="field"><span>Max backups (0 = keep all)</span><input type="number" min="0" max="10000" bind:value={createForm.max_backups} disabled={createSaving} /></label>
          <label class="field">
            <span>Archive type</span>
            <select bind:value={createForm.backup_type} disabled={createSaving}>
              <option value="zip_vault">Zip archive</option>
              <option value="snapshot">Snapshot vault</option>
            </select>
          </label>
        </div>
        <div class="check-row"><input type="checkbox" bind:checked={createForm.compress} disabled={createSaving} /><span><strong>Compress archive</strong><small>Use Crafty's compressed backup writing.</small></span></div>
        <div class="check-row"><input type="checkbox" bind:checked={createForm.shutdown} disabled={createSaving} /><span><strong>Stop server during backup</strong><small>Crafty stops the server before archiving and restarts it afterwards if it was running.</small></span></div>
        <label class="field"><span>Before backup command (optional)</span><input type="text" class="mono" maxlength="512" bind:value={createForm.before} placeholder="say Backup starting" disabled={createSaving} spellcheck="false" /><small>Single Crafty console command sent 5 seconds before the backup starts.</small></label>
        <label class="field"><span>After backup command (optional)</span><input type="text" class="mono" maxlength="512" bind:value={createForm.after} placeholder="say Backup complete" disabled={createSaving} spellcheck="false" /></label>
        <label class="field"><span>Excluded server-relative directories (optional)</span><input type="text" class="mono" maxlength="1024" bind:value={createForm.excluded_dirs} placeholder="cache, logs" disabled={createSaving} spellcheck="false" autocomplete="off" /><small>Comma-separated paths relative to the server directory. Absolute paths and <code>..</code> are rejected.</small></label>
        <p class="hint"><Info size={12} /> The policy is stored under Crafty's configured backup directory for this server. Crafty runs retention after each backup and removes older archives beyond the max count.</p>
        {#if createError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{createError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeCreateModal} disabled={createSaving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={createSaving}>{#if createSaving}<LoaderCircle size={13} class="spin" /> Creating…{:else}<Plus size={13} /> Create policy{/if}</button>
        </div>
      </form>
    </div>
  </div>
{/if}

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1120px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .banner { display: flex; align-items: flex-start; gap: 8px; padding: 9px 11px; border: 1px solid var(--border); border-radius: 8px; margin-bottom: 14px; font-size: 12px; line-height: 1.45; }
  .banner :global(svg) { flex: none; margin-top: 1px; }
  .banner.info { background: var(--info-soft); color: var(--info); border-color: color-mix(in srgb, var(--info) 30%, transparent); }
  .banner.warn { background: var(--warn-soft); color: var(--warn); border-color: color-mix(in srgb, var(--warn) 30%, transparent); }
  .banner.danger { background: var(--danger-soft); color: var(--danger); border-color: color-mix(in srgb, var(--danger) 30%, transparent); }
  .policy { border-top: 1px solid var(--border); padding: 16px 0 22px; }
  .policy:first-of-type { border-top: none; padding-top: 2px; }
  .policy-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; margin-bottom: 10px; }
  .policy-title { min-width: 0; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 14px; font-weight: 620; letter-spacing: -0.015em; }
  h2 :global(svg) { color: var(--muted); }
  .policy-pills { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; }
  .policy-actions { flex: none; display: flex; gap: 6px; }
  .table-wrap { border: 1px solid var(--border); border-radius: 8px; overflow-x: auto; background: var(--surface); }
  .backup-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .backup-table th { text-align: left; padding: 8px 11px; color: var(--faint); font-size: 10.5px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; border-bottom: 1px solid var(--border); white-space: nowrap; }
  .backup-table th.right { text-align: right; }
  .backup-table td { padding: 8px 11px; border-bottom: 1px solid var(--border); vertical-align: middle; }
  .backup-table tr:last-child td { border-bottom: none; }
  .archive-name { color: var(--text-soft); font-size: 11.5px; white-space: nowrap; }
  .size-cell { color: var(--text-soft); white-space: nowrap; }
  .date-cell { color: var(--muted); white-space: nowrap; }
  .rel { margin-left: 6px; color: var(--faint); font-size: 10.5px; }
  .latest-tag { margin-left: 6px; padding: 1px 5px; border-radius: 4px; background: var(--accent-soft); color: var(--accent-bright); font-size: 9.5px; font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; }
  .actions-cell { text-align: right; white-space: nowrap; }
  .actions-cell .btn { margin-left: 5px; }
  .btn.small { height: 26px; padding: 0 8px; font-size: 11.5px; }
  a.btn { text-decoration: none; }
  .empty-row { display: flex; align-items: center; gap: 8px; padding: 13px 12px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); font-size: 12px; }
  .restore-note { display: flex; align-items: flex-start; gap: 5px; margin: 8px 0 0; color: var(--faint); font-size: 11px; line-height: 1.45; }
  .restore-note :global(svg) { flex: none; margin-top: 1px; }
  .state { margin: 36px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state :global(svg) { color: var(--faint); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  .modal-overlay { position: fixed; inset: 0; z-index: 110; display: flex; align-items: flex-start; justify-content: center; padding: 6vh 16px 16px; background: rgba(2, 6, 5, 0.6); backdrop-filter: blur(4px); overflow-y: auto; }
  .modal { width: min(560px, 100%); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 11px; box-shadow: var(--shadow); overflow: hidden; }
  .modal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--border); }
  .modal-head h2 { margin: 0; font-size: 15px; font-weight: 630; }
  .modal-head p { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; }
  .modal-body { padding: 14px 16px 16px; display: grid; gap: 12px; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field input, .field select { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input:focus, .field select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field input:disabled, .field select:disabled { opacity: 0.6; }
  .field code { font-family: var(--font-mono); font-size: 10px; }
  .state-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 7px; }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .field-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { margin-top: 2px; accent-color: var(--accent); }
  .check-row span { display: grid; gap: 1px; }
  .check-row strong { font-weight: 570; }
  .check-row small { color: var(--faint); font-size: 10.5px; }
  .hint { display: flex; align-items: flex-start; gap: 5px; margin: 0; color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .hint :global(svg) { flex: none; margin-top: 1px; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; padding-top: 4px; }
  @media (max-width: 680px) {
    .modal-overlay { padding: 10px; }
    .field-row { grid-template-columns: 1fr; }
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .policy-head { flex-direction: column; }
    .policy-actions { width: 100%; }
    .policy-actions .btn { width: 100%; }
  }
</style>
