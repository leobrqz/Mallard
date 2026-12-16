<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    CalendarClock,
    Check,
    Clock3,
    LoaderCircle,
    LockKeyhole,
    Pencil,
    Play,
    Plus,
    Power,
    PowerOff,
    RefreshCw,
    Repeat,
    Save,
    Trash2,
    X
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { ScheduleItem, SchedulesData, ServerRow } from '../lib/types';

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let data = $state<SchedulesData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let denied = $state(false);
  let busy = $state<string | null>(null);
  let pollTimer: number | null = null;

  let modalOpen = $state(false);
  let editingId = $state<number | null>(null);
  let formError = $state('');
  let saving = $state(false);
  let nameEl = $state<HTMLInputElement | null>(null);
  let form = $state({
    kind: 'regular' as 'regular' | 'reaction',
    name: '',
    action: 'command' as ScheduleItem['action'],
    command: '',
    action_id: '',
    mode: 'basic' as 'basic' | 'cron',
    interval: 1,
    interval_type: 'hours' as 'minutes' | 'hours' | 'days',
    start_time: '04:00',
    cron_string: '',
    enabled: true,
    one_time: false,
    reaction_parent: null as number | null,
    reactionDelay: 0
  });

  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const reactionParents = $derived((data?.schedules ?? []).filter((s) => s.interval_type !== 'reaction'));
  const actionLabels: Record<string, string> = {
    start: 'Start server',
    stop: 'Stop server',
    restart: 'Restart server',
    backup: 'Run backup',
    command: 'Custom command'
  };

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<SchedulesData>(`/servers/${serverId}/schedules`);
      denied = false;
      error = '';
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (!data && status === 403) denied = true;
      else if (!data) error = err instanceof Error ? err.message : 'Could not load schedules';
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

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) setTimeout(() => load(true), 800);
  }

  onMount(() => {
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible' && !modalOpen) load(true);
    }, 12000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
      window.removeEventListener('mallard-server-changed', onServerChanged);
    };
  });

  function describeError(err: unknown): string {
    return err instanceof Error ? err.message : 'Operation failed';
  }

  function resetForm() {
    form = {
      kind: 'regular',
      name: '',
      action: 'command',
      command: '',
      action_id: data?.backup_policies[0]?.id ?? '',
      mode: 'basic',
      interval: 1,
      interval_type: 'hours',
      start_time: '04:00',
      cron_string: '',
      enabled: true,
      one_time: false,
      reaction_parent: null,
      reactionDelay: 0
    };
    formError = '';
  }

  async function openCreate() {
    editingId = null;
    resetForm();
    modalOpen = true;
    await tick();
    nameEl?.focus();
  }

  async function openReaction(parent: ScheduleItem) {
    editingId = null;
    resetForm();
    form.kind = 'reaction';
    form.reaction_parent = parent.id;
    form.reactionDelay = 0;
    form.action = 'command';
    form.command = '';
    form.one_time = false;
    form.enabled = true;
    modalOpen = true;
    await tick();
    nameEl?.focus();
  }

  function openEdit(item: ScheduleItem) {
    editingId = item.id;
    if (item.interval_type === 'reaction') {
      form = {
        kind: 'reaction',
        name: item.name,
        action: item.action,
        command: item.action === 'command' ? item.command : '',
        action_id: item.action_id ?? data?.backup_policies[0]?.id ?? '',
        mode: 'basic',
        interval: 1,
        interval_type: 'hours',
        start_time: '00:00',
        cron_string: '',
        enabled: item.enabled,
        one_time: false,
        reaction_parent: item.parent ?? null,
        reactionDelay: item.delay ?? 0
      };
    } else {
      form = {
        kind: 'regular',
        name: item.name,
        action: item.action,
        command: item.action === 'command' ? item.command : '',
        action_id: item.action_id ?? data?.backup_policies[0]?.id ?? '',
        mode: item.cron_string ? 'cron' : 'basic',
        interval: item.interval > 0 ? item.interval : 1,
        interval_type: (['minutes', 'hours', 'days'].includes(item.interval_type) ? item.interval_type : 'hours') as 'minutes' | 'hours' | 'days',
        start_time: item.start_time || '04:00',
        cron_string: item.cron_string || '',
        enabled: item.enabled,
        one_time: item.one_time,
        reaction_parent: null,
        reactionDelay: 0
      };
    }
    formError = '';
    modalOpen = true;
    tick().then(() => nameEl?.focus());
  }

  function closeModal() {
    if (saving) return;
    modalOpen = false;
  }

  async function submitForm(e: SubmitEvent) {
    e.preventDefault();
    if (saving) return;
    formError = '';
    const name = form.name.trim();
    if (!name) {
      formError = 'Enter a task name.';
      return;
    }
    if (form.action === 'command' && !form.command.trim()) {
      formError = 'Enter the custom command to run.';
      return;
    }
    if (form.action === 'backup' && !form.action_id) {
      formError = 'Choose a backup policy.';
      return;
    }
    if (form.kind === 'reaction') {
      const parentId = Number(form.reaction_parent);
      if (!Number.isInteger(parentId) || parentId <= 0 || !reactionParents.some((p) => p.id === parentId)) {
        formError = 'Choose an existing parent task.';
        return;
      }
      const delay = Number(form.reactionDelay);
      if (!Number.isFinite(delay) || delay < 0) {
        formError = 'Enter a delay of zero or more seconds.';
        return;
      }
    }
    if (form.kind === 'regular' && form.mode === 'cron' && !form.cron_string.trim()) {
      formError = 'Enter a cron expression such as 0 4 * * *.';
      return;
    }
    const payload =
      form.kind === 'reaction'
        ? {
            name,
            action: form.action,
            command: form.action === 'command' ? form.command.trim() : '',
            action_id: form.action === 'backup' ? form.action_id : null,
            interval: 1,
            interval_type: 'reaction',
            start_time: '00:00',
            cron_string: '',
            enabled: form.enabled,
            one_time: false,
            parent: Number(form.reaction_parent),
            delay: Number(form.reactionDelay)
          }
        : {
            name,
            action: form.action,
            command: form.action === 'command' ? form.command.trim() : '',
            action_id: form.action === 'backup' ? form.action_id : null,
            interval: Number(form.interval) || 1,
            interval_type: form.mode === 'basic' ? form.interval_type : '',
            start_time: form.start_time,
            cron_string: form.mode === 'cron' ? form.cron_string.trim() : '',
            enabled: form.enabled,
            one_time: form.one_time
          };
    saving = true;
    try {
      if (editingId === null) {
        await api(`/servers/${serverId}/schedules`, { method: 'POST', body: JSON.stringify(payload) });
        toast(form.kind === 'reaction' ? 'Reaction task created' : 'Scheduled task created', 'success');
      } else {
        await api(`/servers/${serverId}/schedules/${editingId}`, { method: 'PATCH', body: JSON.stringify(payload) });
        toast(form.kind === 'reaction' ? 'Reaction task updated' : 'Scheduled task updated', 'success');
      }
      modalOpen = false;
      await load(true);
      onRefresh();
    } catch (err) {
      formError = describeError(err);
    } finally {
      saving = false;
    }
  }

  async function toggleEnabled(item: ScheduleItem) {
    if (busy) return;
    busy = `toggle:${item.id}`;
    try {
      await api(`/servers/${serverId}/schedules/${item.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled: !item.enabled })
      });
      toast(`${item.name} ${!item.enabled ? 'enabled' : 'disabled'}`, 'success');
      await load(true);
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      busy = null;
    }
  }

  function runNow(item: ScheduleItem) {
    if (busy) return;
    requestConfirm({
      title: `Run ${item.name} now?`,
      body: 'Crafty queues this task immediately outside its schedule. The same action executes as when the schedule fires.',
      target: displayName,
      detail: `Action · ${actionLabels[item.action] ?? item.action}${item.action === 'command' ? ` · ${item.command}` : ''}${item.action === 'backup' ? ` · ${data?.backup_policies.find((p) => p.id === item.action_id)?.name ?? 'backup policy'}` : ''}`,
      confirmLabel: 'Run task now',
      onConfirm: async () => {
        busy = `run:${item.id}`;
        try {
          await api(`/servers/${serverId}/schedules/${item.id}/run`, { method: 'POST' });
          toast(`${item.name} queued for immediate run`, 'success');
          setTimeout(() => { load(true); onRefresh(); }, 1200);
        } finally {
          busy = null;
        }
      }
    });
  }

  function removeTask(item: ScheduleItem) {
    if (busy) return;
    requestConfirm({
      title: `Delete ${item.name}?`,
      body: 'The scheduled task is removed from Crafty and its future runs stop immediately.',
      target: displayName,
      detail: `${actionLabels[item.action] ?? item.action} · task #${item.id}`,
      confirmLabel: 'Delete task',
      tone: 'danger',
      onConfirm: async () => {
        busy = `delete:${item.id}`;
        try {
          await api(`/servers/${serverId}/schedules/${item.id}`, { method: 'DELETE' });
          toast(`Deleted ${item.name}`, 'success');
          await load(true);
          onRefresh();
        } finally {
          busy = null;
        }
      }
    });
  }

  function scheduleSummary(item: ScheduleItem): string {
    if (item.interval_type === 'reaction') return `Delay ${item.delay ?? 0}s · child of task #${item.parent ?? '—'}`;
    if (item.cron_string) return `Cron ${item.cron_string}`;
    const unit = item.interval_type || 'hours';
    return `Every ${item.interval} ${unit}${unit === 'days' ? ` at ${item.start_time}` : ` · start ${item.start_time}`}`;
  }
</script>

<svelte:head><title>{displayName} · Schedules · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Schedules</h1>
          <span class="pill">{displayName}</span>
          <span class="pill" class:pill-ok={data?.running} class:pill-warn={data ? !data.running : false}>{data?.running ? 'Server online' : 'Server offline'}</span>
        </div>
        <p class="head-sub">Scheduled tasks managed by Crafty's APScheduler · {data?.schedules.length ?? 0} task{ (data?.schedules.length ?? 0) === 1 ? '' : 's'} recorded</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh schedules" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn btn-primary" onclick={openCreate} disabled={denied || !data}><Plus size={13} /> New task</button>
      </div>
    </header>

    {#if denied}
      <div class="state"><LockKeyhole size={22} /><h2>Schedule access restricted</h2><p>Your role does not have the Schedule permission on this server. Ask an administrator to update your Crafty role.</p></div>
    {:else if error && !data}
      <div class="state"><AlertTriangle size={22} /><h2>Could not load schedules</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading scheduled tasks…</div>
    {:else if data}
      {#if data.schedules.length === 0}
        <div class="empty-state">
          <CalendarClock size={24} />
          <h2>No scheduled tasks yet</h2>
          <p>Create a task to start, restart, stop, back up or run a console command on a recurring interval or cron expression.</p>
          <button class="btn btn-primary" onclick={openCreate}><Plus size={13} /> Create first task</button>
        </div>
      {:else}
        <div class="task-list">
          {#each data.schedules as item (item.id)}
            <article class="task" class:disabled={!item.enabled}>
              <button
                class="toggle-btn"
                class:on={item.enabled}
                onclick={() => toggleEnabled(item)}
                disabled={busy !== null}
                aria-label={item.enabled ? `Disable ${item.name}` : `Enable ${item.name}`}
                title={item.enabled ? 'Enabled — click to disable' : 'Disabled — click to enable'}
              >
                {#if item.enabled}<Power size={15} />{:else}<PowerOff size={15} />{/if}
              </button>
              <div class="task-main">
                <div class="task-title">
                  <strong>{item.name}</strong>
                  <span class="pill action-pill" class:cmd={item.action === 'command'}>{actionLabels[item.action] ?? item.action}</span>
                  {#if item.one_time}<span class="pill pill-warn">One-time</span>{/if}
                  {#if item.interval_type === 'reaction'}<span class="pill">Reaction</span>{/if}
                  <span class="pill" class:pill-ok={item.enabled} class:pill-warn={!item.enabled}>{item.enabled ? 'Enabled' : 'Disabled'}</span>
                </div>
                <div class="task-meta">
                  {#if item.action === 'command'}
                    <code class="task-command">{item.command}</code>
                  {:else if item.action === 'backup'}
                    <span>Policy · {data.backup_policies.find((p) => p.id === item.action_id)?.name ?? item.action_id ?? '—'}</span>
                  {:else}
                    <span>{actionLabels[item.action]}</span>
                  {/if}
                  <span class="sep">·</span>
                  <span><Repeat size={12} /> {scheduleSummary(item)}</span>
                  {#if item.next_run && item.interval_type !== 'reaction'}
                    <span class="sep">·</span>
                    <span><Clock3 size={12} /> Next {item.next_run}</span>
                  {/if}
                </div>
              </div>
              <div class="task-actions">
                <button class="btn small" onclick={() => runNow(item)} disabled={busy !== null} title={item.action === 'command' ? 'Queue this command immediately' : `Run ${actionLabels[item.action]} now`}><Play size={12} /> Run now</button>
                <button class="btn small" onclick={() => openEdit(item)} disabled={busy !== null} title="Edit task"><Pencil size={12} /> Edit</button>
                {#if item.interval_type !== 'reaction'}
                  <button class="btn small" onclick={() => openReaction(item)} disabled={busy !== null} title={`Add reaction task after ${item.name}`}><Repeat size={12} /> Add reaction</button>
                {/if}
                <button class="btn small btn-danger" onclick={() => removeTask(item)} disabled={busy !== null} title="Delete task"><Trash2 size={12} /> Delete</button>
              </div>
            </article>
          {/each}
        </div>
        <p class="footer-note">Tasks run through Crafty's command queue with audit logging. Reaction tasks run a chosen action after a delay when their parent task fires.</p>
      {/if}
    {/if}
  </div>
</div>

{#if modalOpen}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closeModal(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="schedule-form-title">
      <div class="modal-head">
        <div>
          <h2 id="schedule-form-title">
            {form.kind === 'reaction'
              ? editingId === null ? 'New reaction task' : 'Edit reaction task'
              : editingId === null ? 'New scheduled task' : 'Edit scheduled task'}
          </h2>
          <p>{displayName} · {form.kind === 'reaction' ? 'runs as a reaction through Crafty\'s scheduler' : 'runs through Crafty\'s scheduler'}</p>
        </div>
        <button class="icon-btn" onclick={closeModal} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body scroll-thin" onsubmit={submitForm}>
        {#if form.kind === 'reaction'}
          <div class="info-strip"><Repeat size={13} /><span>Reaction task: runs after its parent task fires, after the chosen delay.</span></div>
          <div class="field-row">
            <label class="field">
              <span>Parent task</span>
              <select bind:value={form.reaction_parent} disabled={saving}>
                {#if reactionParents.length === 0}<option value={-1}>No regular tasks available</option>{/if}
                {#each reactionParents as parent (parent.id)}
                  <option value={parent.id}>{parent.name} (#{parent.id})</option>
                {/each}
              </select>
            </label>
            <label class="field">
              <span>Delay (seconds)</span>
              <input type="number" min="0" max="86400" bind:value={form.reactionDelay} disabled={saving} placeholder="0" />
            </label>
          </div>
        {/if}
        <label class="field">
          <span>Task name</span>
          <input bind:this={nameEl} type="text" maxlength="64" bind:value={form.name} placeholder={form.kind === 'reaction' ? 'Reaction name' : 'Nightly backup'} disabled={saving} />
        </label>
        <div class="field-row">
          <label class="field">
            <span>Action</span>
            <select bind:value={form.action} disabled={saving}>
              <option value="start">Start server</option>
              <option value="restart">Restart server</option>
              <option value="stop">Stop server</option>
              <option value="backup">Run backup</option>
              <option value="command">Custom command</option>
            </select>
          </label>
          {#if form.action === 'backup'}
            <label class="field">
              <span>Backup policy</span>
              <select bind:value={form.action_id} disabled={saving}>
                {#if (data?.backup_policies.length ?? 0) === 0}<option value="">No backup policies available</option>{/if}
                {#each data?.backup_policies ?? [] as policy (policy.id)}
                  <option value={policy.id}>{policy.name}</option>
                {/each}
              </select>
            </label>
          {/if}
        </div>
        {#if form.action === 'command'}
          <label class="field">
            <span>Console command</span>
            <input type="text" class="mono" maxlength="512" bind:value={form.command} placeholder="say Server restarting in 5 minutes" disabled={saving} spellcheck="false" autocomplete="off" />
            <small>One line, up to 512 characters; leading slash is optional. The command runs through the authorized console path.</small>
          </label>
        {:else if form.action !== 'backup'}
          <div class="info-strip"><AlertTriangle size={13} /><span>{form.action === 'stop' ? 'Stopping will disconnect players; the server will remain offline until started manually or by another task.' : form.action === 'restart' ? 'Players will be disconnected while the server restarts.' : 'Starts the server if it is currently stopped.'}</span></div>
        {/if}

        {#if form.kind === 'reaction'}
          <div class="info-strip"><Repeat size={13} /><span>Runs {Number(form.reactionDelay) || 0} seconds after parent task #{form.reaction_parent ?? '—'} fires. Timing controls do not apply to reaction tasks.</span></div>
        {:else}
          <div class="field">
            <span>Timing</span>
            <div class="segmented" role="group" aria-label="Timing type">
              <button type="button" class:active={form.mode === 'basic'} onclick={() => (form.mode = 'basic')}>Simple interval</button>
              <button type="button" class:active={form.mode === 'cron'} onclick={() => (form.mode = 'cron')}>Cron expression</button>
            </div>
          </div>
          {#if form.mode === 'basic'}
            <div class="field-row three">
              <label class="field">
                <span>Every</span>
                <input type="number" min="1" max="100000" bind:value={form.interval} disabled={saving} />
              </label>
              <label class="field">
                <span>Unit</span>
                <select bind:value={form.interval_type} disabled={saving}>
                  <option value="minutes">Minutes</option>
                  <option value="hours">Hours</option>
                  <option value="days">Days</option>
                </select>
              </label>
              <label class="field">
                <span>Start time (HH:MM)</span>
                <input type="text" class="mono" bind:value={form.start_time} placeholder="04:00" disabled={saving} maxlength="5" />
              </label>
            </div>
            <small class="hint-text">For daily tasks, start time is the time of day. For minutes/hours Crafty uses it as the schedule anchor.</small>
          {:else}
            <label class="field">
              <span>Cron expression (5 fields: minute hour day month weekday)</span>
              <input type="text" class="mono" bind:value={form.cron_string} placeholder="0 4 * * *" disabled={saving} spellcheck="false" autocomplete="off" />
              <small>Examples: <code>0 4 * * *</code> daily at 04:00 · <code>*/15 * * * *</code> every 15 minutes · <code>0 3 * * 0</code> Sundays at 03:00.</small>
            </label>
          {/if}
        {/if}

        <div class="checks">
          <label class="check-row"><input type="checkbox" bind:checked={form.enabled} disabled={saving} /><span><strong>Enabled</strong><small>Start running according to the schedule immediately.</small></span></label>
          {#if form.kind !== 'reaction'}
            <label class="check-row"><input type="checkbox" bind:checked={form.one_time} disabled={saving} /><span><strong>One-time task</strong><small>Crafty deletes the task after its first successful run.</small></span></label>
          {/if}
        </div>

        {#if formError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{formError}</span></div>{/if}

        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeModal} disabled={saving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={saving}>
            {#if saving}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> {editingId === null ? 'Create task' : 'Save changes'}{/if}
          </button>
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
  .head-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; flex: none; }
  .task-list { display: grid; gap: 8px; }
  .task { display: flex; align-items: flex-start; gap: 11px; padding: 11px 12px; border: 1px solid var(--border); border-radius: 9px; background: var(--surface); }
  .task.disabled { opacity: 0.72; }
  .toggle-btn { width: 32px; height: 32px; flex: none; display: inline-flex; align-items: center; justify-content: center; margin-top: 2px; border: 1px solid var(--border-strong); border-radius: 8px; background: var(--bg-elevated); color: var(--faint); }
  .toggle-btn.on { color: var(--accent-bright); border-color: var(--accent-border); background: var(--accent-soft); }
  .toggle-btn:hover:not(:disabled) { border-color: var(--accent); }
  .task-main { flex: 1; min-width: 0; display: grid; gap: 5px; }
  .task-title { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
  .task-title strong { font-size: 13px; font-weight: 620; margin-right: 2px; }
  .action-pill.cmd { color: var(--info); border-color: color-mix(in srgb, var(--info) 30%, transparent); background: var(--info-soft); }
  .task-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; color: var(--muted); font-size: 11.5px; line-height: 1.5; }
  .task-meta span { display: inline-flex; align-items: center; gap: 3px; }
  .task-command { font-family: var(--font-mono); font-size: 11px; color: var(--text-soft); background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 4px; padding: 1px 5px; max-width: 100%; overflow-wrap: anywhere; white-space: pre-wrap; }
  .sep { color: var(--faint); }
  .task-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; flex: none; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .footer-note { margin: 16px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  .empty-state { display: grid; justify-items: center; gap: 7px; text-align: center; padding: 46px 20px; border: 1px dashed var(--border-strong); border-radius: 9px; color: var(--muted); }
  .empty-state :global(svg) { color: var(--faint); }
  .empty-state h2 { margin: 4px 0 0; font-size: 16px; color: var(--text); }
  .empty-state p { margin: 0 0 10px; max-width: 420px; font-size: 12.5px; line-height: 1.55; }
  .state { margin: 44px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin: 4px 0 0; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  .modal-overlay { position: fixed; inset: 0; z-index: 110; display: flex; align-items: flex-start; justify-content: center; padding: 6vh 16px 16px; background: rgba(2, 6, 5, 0.6); backdrop-filter: blur(4px); overflow-y: auto; }
  .modal { width: min(560px, 100%); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 11px; box-shadow: var(--shadow); overflow: hidden; }
  .modal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--border); }
  .modal-head h2 { margin: 0; font-size: 15px; font-weight: 630; }
  .modal-head p { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; }
  .modal-body { padding: 14px 16px 16px; display: grid; gap: 12px; max-height: calc(90vh - 70px); overflow-y: auto; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field input, .field select { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input:focus, .field select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field small, .hint-text { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.45; }
  .field small code, .hint-text code { font-family: var(--font-mono); color: var(--muted); }
  .field-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .field-row.three { grid-template-columns: 1fr 1fr 1.2fr; }
  .segmented { display: inline-flex; padding: 2px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); width: fit-content; }
  .segmented button { height: 26px; padding: 0 10px; border: none; border-radius: 5px; background: transparent; color: var(--muted); font-size: 11.5px; font-weight: 560; }
  .segmented button.active { background: var(--surface-active); color: var(--text); box-shadow: inset 0 0 0 1px var(--border-strong); }
  .info-strip { display: flex; align-items: flex-start; gap: 7px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--info) 28%, transparent); border-radius: 6px; background: var(--info-soft); color: var(--info); font-size: 11.5px; line-height: 1.45; }
  .info-strip :global(svg) { flex: none; margin-top: 1px; }
  .checks { display: grid; gap: 8px; padding-top: 2px; }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { margin-top: 2px; accent-color: var(--accent); }
  .check-row span { display: grid; gap: 1px; }
  .check-row strong { font-weight: 570; }
  .check-row small { color: var(--faint); font-size: 10.5px; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .form-error :global(svg) { flex: none; margin-top: 1px; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; padding-top: 4px; }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .task { flex-wrap: wrap; }
    .task-actions { width: 100%; padding-left: 43px; }
    .field-row, .field-row.three { grid-template-columns: 1fr; }
    .modal-overlay { padding: 10px; }
  }
</style>
