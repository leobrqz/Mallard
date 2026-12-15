<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    Check,
    ExternalLink,
    Info,
    LoaderCircle,
    LockKeyhole,
    Pencil,
    Plus,
    Power,
    PowerOff,
    RefreshCw,
    Save,
    Trash2,
    Webhook,
    X
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { ServerRow, WebhookItem, WebhooksData } from '../lib/types';

  let { server, serverId, onRefresh }: { server: ServerRow | null; serverId: string; onRefresh: () => Promise<void> | void } = $props();

  let data = $state<WebhooksData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let denied = $state(false);
  let busy = $state<string | null>(null);
  let modalOpen = $state(false);
  let editingId = $state<number | null>(null);
  let saving = $state(false);
  let formError = $state('');
  let nameEl = $state<HTMLInputElement | null>(null);
  let form = $state({
    name: '',
    webhook_type: 'Discord',
    url: '',
    keep_url_hint: '',
    bot_name: 'Mallard',
    color: '#10b981',
    triggers: [] as string[],
    body: '',
    enabled: true
  });

  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const eventLabels: Record<string, string> = {
    start_server: 'Server started',
    stop_server: 'Server stopped',
    crash_detected: 'Crash detected',
    backup_server: 'Backup finished',
    jar_update: 'Server jar updated',
    send_command: 'Console command sent'
  };

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<WebhooksData>(`/servers/${serverId}/webhooks`);
      denied = false;
      error = '';
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (!data && status === 403) denied = true;
      else if (!data) error = err instanceof Error ? err.message : 'Could not load webhooks';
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

  onMount(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible' && !modalOpen) load(true);
    }, 12000);
    return () => window.clearInterval(timer);
  });

  function describeError(err: unknown): string {
    return err instanceof Error ? err.message : 'Operation failed';
  }

  async function openCreate() {
    editingId = null;
    form = {
      name: '',
      webhook_type: data?.providers[0] ?? 'Discord',
      url: '',
      keep_url_hint: '',
      bot_name: 'Mallard',
      color: '#10b981',
      triggers: ['start_server', 'stop_server', 'crash_detected'],
      body: '',
      enabled: true
    };
    formError = '';
    modalOpen = true;
    await tick();
    nameEl?.focus();
  }

  function openEdit(item: WebhookItem) {
    editingId = item.id;
    form = {
      name: item.name,
      webhook_type: item.webhook_type,
      url: '',
      keep_url_hint: item.url_masked,
      bot_name: item.bot_name,
      color: item.color,
      triggers: [...item.triggers],
      body: item.body,
      enabled: item.enabled
    };
    formError = '';
    modalOpen = true;
    tick().then(() => nameEl?.focus());
  }

  function closeModal() {
    if (saving) return;
    modalOpen = false;
  }

  function toggleTrigger(id: string) {
    if (form.triggers.includes(id)) form.triggers = form.triggers.filter((t) => t !== id);
    else form.triggers = [...form.triggers, id];
  }

  async function submitForm(e: SubmitEvent) {
    e.preventDefault();
    if (saving) return;
    formError = '';
    if (!form.name.trim()) {
      formError = 'Enter a webhook name.';
      return;
    }
    if (editingId === null && !form.url.trim()) {
      formError = 'Enter the webhook URL.';
      return;
    }
    if (form.triggers.length === 0) {
      formError = 'Select at least one trigger event.';
      return;
    }
    const payload: Record<string, unknown> = {
      name: form.name.trim(),
      webhook_type: form.webhook_type,
      bot_name: form.bot_name.trim() || 'Mallard',
      color: form.color.trim(),
      triggers: form.triggers,
      body: form.body,
      enabled: form.enabled
    };
    if (form.url.trim()) payload.url = form.url.trim();
    saving = true;
    try {
      if (editingId === null) {
        await api(`/servers/${serverId}/webhooks`, { method: 'POST', body: JSON.stringify(payload) });
        toast('Webhook created', 'success');
      } else {
        await api(`/servers/${serverId}/webhooks/${editingId}`, { method: 'PATCH', body: JSON.stringify(payload) });
        toast('Webhook updated', 'success');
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

  async function toggleEnabled(item: WebhookItem) {
    if (busy) return;
    busy = `toggle:${item.id}`;
    try {
      await api(`/servers/${serverId}/webhooks/${item.id}`, { method: 'PATCH', body: JSON.stringify({ enabled: !item.enabled }) });
      toast(`${item.name} ${!item.enabled ? 'enabled' : 'disabled'}`, 'success');
      await load(true);
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      busy = null;
    }
  }

  function removeWebhook(item: WebhookItem) {
    if (busy) return;
    requestConfirm({
      title: `Delete ${item.name}?`,
      body: 'Crafty stops sending notifications to this webhook immediately. The stored URL is removed from the panel database.',
      target: displayName,
      detail: `${item.webhook_type} · ${item.url_masked} · ${item.triggers.length} trigger${item.triggers.length === 1 ? '' : 's'}`,
      confirmLabel: 'Delete webhook',
      tone: 'danger',
      onConfirm: async () => {
        busy = `delete:${item.id}`;
        try {
          await api(`/servers/${serverId}/webhooks/${item.id}`, { method: 'DELETE' });
          toast(`Deleted ${item.name}`, 'success');
          await load(true);
          onRefresh();
        } finally {
          busy = null;
        }
      }
    });
  }
</script>

<svelte:head><title>{displayName} · Webhooks · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Webhooks</h1>
          <span class="pill">{displayName}</span>
          <span class="pill" class:pill-ok={data?.webhooks.length}>{data?.webhooks.length ?? 0} configured</span>
        </div>
        <p class="head-sub">Outbound notifications delivered by Crafty's preserved webhook engine · URLs are write-only secrets and never returned to the browser</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh webhooks" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => window.location.assign(`/panel/server_webhooks?id=${serverId}`)}><ExternalLink size={12} /> Legacy webhooks</button>
        <button class="btn btn-primary" onclick={openCreate} disabled={denied || !data}><Plus size={13} /> New webhook</button>
      </div>
    </header>

    {#if denied}
      <div class="state"><LockKeyhole size={22} /><h2>Webhook access restricted</h2><p>Your role does not have the Config permission on this server. Ask an administrator to update your Crafty role.</p></div>
    {:else if error && !data}
      <div class="state"><AlertTriangle size={22} /><h2>Could not load webhooks</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading webhooks…</div>
    {:else if data}
      <div class="info-banner"><Info size={14} /><span>Webhooks are sent by Crafty on the selected server events. Mallard creates, edits, toggles and deletes them through audit-logged backend calls; it does not send test messages to external services from the browser.</span></div>
      {#if data.webhooks.length === 0}
        <div class="empty-state">
          <Webhook size={24} />
          <h2>No webhooks configured</h2>
          <p>Add a Discord, Slack, Mattermost or Teams webhook to notify your team when the server starts, stops, crashes, finishes a backup or receives a console command.</p>
          <button class="btn btn-primary" onclick={openCreate}><Plus size={13} /> Add first webhook</button>
        </div>
      {:else}
        <div class="hook-list">
          {#each data.webhooks as item (item.id)}
            <article class="hook" class:disabled={!item.enabled}>
              <button class="toggle-btn" class:on={item.enabled} onclick={() => toggleEnabled(item)} disabled={busy !== null} aria-label={item.enabled ? `Disable ${item.name}` : `Enable ${item.name}`} title={item.enabled ? 'Enabled — click to disable' : 'Disabled — click to enable'}>
                {#if item.enabled}<Power size={15} />{:else}<PowerOff size={15} />{/if}
              </button>
              <div class="hook-main">
                <div class="hook-title">
                  <strong>{item.name}</strong>
                  <span class="pill provider-pill"><span class="color-dot" style={`background:${item.color}`}></span>{item.webhook_type}</span>
                  <span class="pill" class:pill-ok={item.enabled} class:pill-warn={!item.enabled}>{item.enabled ? 'Enabled' : 'Disabled'}</span>
                </div>
                <div class="hook-meta">
                  <span class="mono url">{item.url_masked}</span>
                  <span class="sep">·</span>
                  <span>Bot {item.bot_name}</span>
                  <span class="sep">·</span>
                  <span class="triggers">
                    {#each item.triggers as trig (trig)}
                      <span class="trigger-tag">{eventLabels[trig] ?? trig}</span>
                    {/each}
                  </span>
                </div>
                {#if item.body}<p class="hook-body mono">{item.body}</p>{/if}
              </div>
              <div class="hook-actions">
                <button class="btn small" onclick={() => openEdit(item)} disabled={busy !== null}><Pencil size={12} /> Edit</button>
                <button class="btn small btn-danger" onclick={() => removeWebhook(item)} disabled={busy !== null}><Trash2 size={12} /> Delete</button>
              </div>
            </article>
          {/each}
        </div>
      {/if}
    {/if}
  </div>
</div>

{#if modalOpen && data}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closeModal(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="webhook-form-title">
      <div class="modal-head">
        <div>
          <h2 id="webhook-form-title">{editingId === null ? 'New webhook' : 'Edit webhook'}</h2>
          <p>{displayName} · delivered by Crafty's webhook engine</p>
        </div>
        <button class="icon-btn" onclick={closeModal} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body scroll-thin" onsubmit={submitForm}>
        <div class="field-row">
          <label class="field">
            <span>Name</span>
            <input bind:this={nameEl} type="text" maxlength="64" bind:value={form.name} placeholder="Ops Discord" disabled={saving} />
          </label>
          <label class="field">
            <span>Provider</span>
            <select bind:value={form.webhook_type} disabled={saving}>
              {#each data.providers as provider (provider)}<option value={provider}>{provider}</option>{/each}
            </select>
          </label>
        </div>
        <label class="field">
          <span>Webhook URL {editingId !== null ? '(leave blank to keep the stored secret URL)' : ''}</span>
          <input type="password" class="mono" bind:value={form.url} placeholder={editingId !== null ? `Stored · ${form.keep_url_hint}` : 'https://discord.com/api/webhooks/…'} disabled={saving} autocomplete="new-password" spellcheck="false" />
          {#if editingId !== null}<small class="stored-url">Stored URL: <span class="mono">{form.keep_url_hint}</span> — leave blank to keep it. The full secret URL is never sent back to the browser.</small>{/if}
          <small>Only http/https URLs are accepted. The stored URL is never sent back to the browser; Mallard receives a masked host only.</small>
        </label>
        <div class="field-row">
          <label class="field">
            <span>Bot display name</span>
            <input type="text" maxlength="64" bind:value={form.bot_name} disabled={saving} />
          </label>
          <label class="field">
            <span>Embed color</span>
            <div class="color-field">
              <span class="color-swatch" style={`background:${/^#[0-9a-fA-F]{6}$/.test(form.color) ? form.color : '#005cd1'}`}></span>
              <input type="text" class="mono" maxlength="7" bind:value={form.color} disabled={saving} placeholder="#10b981" />
            </div>
          </label>
        </div>
        <div class="field">
          <span>Trigger events</span>
          <div class="trigger-grid">
            {#each data.events as ev (ev.id)}
              <label class="trigger-check">
                <input type="checkbox" checked={form.triggers.includes(ev.id)} onchange={() => toggleTrigger(ev.id)} disabled={saving} />
                <span><strong>{eventLabels[ev.id] ?? ev.id}</strong><small class="mono">{ev.id}</small></span>
              </label>
            {/each}
          </div>
        </div>
        <label class="field">
          <span>Body template (optional)</span>
          <textarea class="mono" rows="3" maxlength="4000" bind:value={form.body} placeholder={'Leave blank for the provider default, or use variables like {server_name} and {event_type}.'} disabled={saving} spellcheck="false"></textarea>
          <small>Additional variables depend on the event (for example backup_name, backup_status, command). Template text is stored by Crafty, not evaluated in Mallard.</small>
        </label>
        <label class="check-row"><input type="checkbox" bind:checked={form.enabled} disabled={saving} /><span><strong>Enabled</strong><small>Deliver notifications for the selected events right away.</small></span></label>
        {#if formError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{formError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeModal} disabled={saving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={saving}>
            {#if saving}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> {editingId === null ? 'Create webhook' : 'Save changes'}{/if}
          </button>
        </div>
      </form>
    </div>
  </div>
{/if}

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1080px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 14px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; flex: none; }
  .info-banner { display: flex; align-items: flex-start; gap: 7px; padding: 8px 10px; margin-bottom: 14px; border: 1px solid color-mix(in srgb, var(--info) 28%, transparent); border-radius: 7px; background: var(--info-soft); color: var(--info); font-size: 11.5px; line-height: 1.45; }
  .info-banner :global(svg) { flex: none; margin-top: 1px; }
  .hook-list { display: grid; gap: 8px; }
  .hook { display: flex; align-items: flex-start; gap: 11px; padding: 11px 12px; border: 1px solid var(--border); border-radius: 9px; background: var(--surface); }
  .hook.disabled { opacity: 0.72; }
  .toggle-btn { width: 32px; height: 32px; flex: none; display: inline-flex; align-items: center; justify-content: center; margin-top: 2px; border: 1px solid var(--border-strong); border-radius: 8px; background: var(--bg-elevated); color: var(--faint); }
  .toggle-btn.on { color: var(--accent-bright); border-color: var(--accent-border); background: var(--accent-soft); }
  .hook-main { flex: 1; min-width: 0; display: grid; gap: 4px; }
  .hook-title { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
  .hook-title strong { font-size: 13px; font-weight: 620; margin-right: 2px; }
  .provider-pill { gap: 5px; }
  .color-dot { width: 8px; height: 8px; border-radius: 50%; border: 1px solid var(--border-strong); }
  .hook-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; color: var(--muted); font-size: 11.5px; }
  .url { color: var(--text-soft); font-size: 11px; }
  .sep { color: var(--faint); }
  .triggers { display: inline-flex; flex-wrap: wrap; gap: 4px; }
  .trigger-tag { padding: 1px 5px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg-elevated); color: var(--muted); font-size: 10px; }
  .hook-body { margin: 2px 0 0; color: var(--faint); font-size: 10.5px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 44px; overflow: hidden; }
  .hook-actions { display: flex; align-items: center; gap: 5px; flex: none; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .empty-state { display: grid; justify-items: center; gap: 7px; text-align: center; padding: 46px 20px; border: 1px dashed var(--border-strong); border-radius: 9px; color: var(--muted); }
  .empty-state :global(svg) { color: var(--faint); }
  .empty-state h2 { margin: 4px 0 0; font-size: 16px; color: var(--text); }
  .empty-state p { margin: 0 0 10px; max-width: 440px; font-size: 12.5px; line-height: 1.55; }
  .state { margin: 44px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin: 4px 0 0; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  .modal-overlay { position: fixed; inset: 0; z-index: 110; display: flex; align-items: flex-start; justify-content: center; padding: 6vh 16px 16px; background: rgba(2, 6, 5, 0.6); backdrop-filter: blur(4px); overflow-y: auto; }
  .modal { width: min(580px, 100%); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 11px; box-shadow: var(--shadow); overflow: hidden; }
  .modal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--border); }
  .modal-head h2 { margin: 0; font-size: 15px; font-weight: 630; }
  .modal-head p { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; }
  .modal-body { padding: 14px 16px 16px; display: grid; gap: 12px; max-height: calc(90vh - 70px); overflow-y: auto; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field input, .field select, .field textarea { width: 100%; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 7px 9px; font-size: 12.5px; outline: none; }
  .field input, .field select { height: 34px; padding-top: 0; padding-bottom: 0; }
  .field textarea { resize: vertical; line-height: 1.5; font-size: 11.5px; }
  .field input:focus, .field select:focus, .field textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .stored-url { color: var(--muted) !important; }
  .field-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .color-field { display: flex; align-items: center; gap: 7px; }
  .color-swatch { width: 28px; height: 28px; flex: none; border-radius: 6px; border: 1px solid var(--border-strong); }
  .trigger-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
  .trigger-check { display: flex; align-items: flex-start; gap: 7px; padding: 7px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); font-weight: 450; }
  .trigger-check input { width: auto; height: auto; margin-top: 2px; accent-color: var(--accent); }
  .trigger-check span { display: grid; gap: 1px; }
  .trigger-check strong { font-size: 11.5px; font-weight: 560; color: var(--text-soft); }
  .trigger-check small { font-size: 9.5px; color: var(--faint); }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { margin-top: 2px; accent-color: var(--accent); }
  .check-row span { display: grid; gap: 1px; }
  .check-row strong { font-weight: 570; }
  .check-row small { color: var(--faint); font-size: 10.5px; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; padding-top: 4px; }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .hook { flex-wrap: wrap; }
    .hook-actions { width: 100%; padding-left: 43px; }
    .field-row, .trigger-grid { grid-template-columns: 1fr; }
    .modal-overlay { padding: 10px; }
  }
</style>
