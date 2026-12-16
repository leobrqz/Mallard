<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    Check,
    ChevronRight,
    Copy,
    ExternalLink,
    Info,
    LoaderCircle,
    LockKeyhole,
    Moon,
    PlugZap,
    RefreshCw,
    Settings as SettingsIcon,
    ShieldCheck,
    Sun,
    UserRound,
    X
  } from '@lucide/svelte';
  import { api, apiV2, ApiError } from '../lib/api';
  import { themeState, applyTheme } from '../lib/theme.svelte';
  import { ui, toast } from '../lib/ui.svelte';
  import { navigate } from '../lib/router.svelte';
  import type { IntegrationsData, MeData, Permissions, ServerRow } from '../lib/types';
  import { relativeTime } from '../lib/format';
  import AppUpdate from './AppUpdate.svelte';

  let {
    me,
    activeServer,
    onLogout
  }: {
    me: MeData;
    activeServer: ServerRow | null;
    onLogout: () => void;
  } = $props();

  let integrations = $state<IntegrationsData | null>(null);
  let loading = $state(false);
  let error = $state('');
  let copied = $state<string | null>(null);
  let downloadingSupport = $state(false);

  let passwordModal = $state(false);
  let passwordSaving = $state(false);
  let passwordError = $state('');
  let newPassword = $state('');
  let confirmPassword = $state('');
  let passwordInputEl = $state<HTMLInputElement | null>(null);

  const permissionLabels: [keyof Permissions, string, string][] = [
    ['commands', 'Commands', 'Send console commands and control server lifecycle'],
    ['terminal', 'Terminal', 'Live virtual terminal stream and plugin moderation'],
    ['logs', 'Logs', 'Read log files and log buffer'],
    ['schedule', 'Schedule', 'View and manage scheduled tasks'],
    ['backup', 'Backup', 'Run backups, download and restore archives'],
    ['files', 'Files', 'Browse, edit, upload and delete server files'],
    ['config', 'Config', 'Edit server configuration and update center'],
    ['players', 'Players', 'View bans and moderate players']
  ];

  async function loadIntegrations(silent = false) {
    if (!activeServer) {
      integrations = null;
      return;
    }
    if (!silent) loading = true;
    try {
      integrations = await api<IntegrationsData>(`/servers/${activeServer.id}/integrations`);
      error = '';
    } catch (err) {
      if (!integrations) error = err instanceof Error ? err.message : 'Could not load integrations';
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    activeServer?.id;
    integrations = null;
    error = '';
    loadIntegrations();
  });

  onMount(() => {
    loadIntegrations();
  });

  function setTheme(theme: 'light' | 'dark') {
    applyTheme(theme);
    toast(`Theme set to ${theme}`, 'success');
  }

  async function copyPath(path: string) {
    try {
      await navigator.clipboard.writeText(path);
    } catch {
      // clipboard can be unavailable without permission; still show feedback
    }
    copied = path;
    toast('Path copied', 'success');
    window.setTimeout(() => {
      if (copied === path) copied = null;
    }, 1600);
  }

  async function openPasswordModal() {
    newPassword = '';
    confirmPassword = '';
    passwordError = '';
    passwordModal = true;
    await tick();
    passwordInputEl?.focus();
  }

  function closePasswordModal() {
    if (!passwordSaving) passwordModal = false;
  }

  async function savePassword(e: SubmitEvent) {
    e.preventDefault();
    if (passwordSaving) return;
    passwordError = '';
    if (newPassword.length < 8) {
      passwordError = 'Password must be at least 8 characters.';
      return;
    }
    if (newPassword !== confirmPassword) {
      passwordError = 'Passwords do not match.';
      return;
    }
    passwordSaving = true;
    try {
      await apiV2('/users/@me/', { method: 'PATCH', body: JSON.stringify({ password: newPassword }) });
      toast('Password updated', 'success');
      newPassword = '';
      confirmPassword = '';
      passwordModal = false;
    } catch (err) {
      passwordError = err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Could not update password';
    } finally {
      passwordSaving = false;
    }
  }

  async function downloadSupportLogs() {
    if (downloadingSupport) return;
    downloadingSupport = true;
    try {
      const res = await fetch('/api/v3/mallard/support-logs', { credentials: 'same-origin' });
      if (!res.ok) {
        let message = `Could not build support logs (HTTP ${res.status})`;
        try {
          const body = await res.json();
          if (body?.error_data) message = body.error_data;
        } catch {
          // keep generic message
        }
        toast(message, 'error');
        return;
      }
      const blob = await res.blob();
      const disposition = res.headers.get('content-disposition') ?? '';
      const match = disposition.match(/filename="([^"]+)"/);
      const filename = match?.[1] ?? 'mallard-support-logs.zip';
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1500);
      toast(`Support archive built (${Math.round(blob.size / 1024)} KB)`, 'success');
    } catch {
      toast('Could not download support logs', 'error');
    } finally {
      downloadingSupport = false;
    }
  }
</script>

<svelte:head><title>Settings · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Settings</h1>
          <span class="pill">Local build · {me.product.version}</span>
        </div>
        <p class="head-sub">Appearance, account, per-server permissions, OpenMetrics and integration status</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => { ui.aboutOpen = true; }} aria-label="About and licenses" title="About &amp; licenses"><Info size={15} /></button>
      </div>
    </header>

    <div class="layout">
      <div class="main-col">
        <section class="section">
          <div class="section-head">
            <div>
              <h2><Sun size={15} /> Appearance</h2>
              <p class="sub">Theme is stored in this browser only and applies to every Mallard page.</p>
            </div>
          </div>
          <div class="theme-grid" role="group" aria-label="Theme">
            <button class="theme-option" class:active={themeState.theme === 'dark'} onclick={() => setTheme('dark')} aria-pressed={themeState.theme === 'dark'}>
              <span class="theme-preview dark-prev"><span></span><span></span><span></span></span>
              <span class="theme-copy"><strong><Moon size={13} /> Dark</strong><small>Graphite surfaces, emerald selection</small></span>
              {#if themeState.theme === 'dark'}<Check size={14} class="check" />{/if}
            </button>
            <button class="theme-option" class:active={themeState.theme === 'light'} onclick={() => setTheme('light')} aria-pressed={themeState.theme === 'light'}>
              <span class="theme-preview light-prev"><span></span><span></span><span></span></span>
              <span class="theme-copy"><strong><Sun size={13} /> Light</strong><small>Near-white surfaces, same emerald accent</small></span>
              {#if themeState.theme === 'light'}<Check size={14} class="check" />{/if}
            </button>
          </div>
          <p class="hint"><Info size={12} /> Motion is kept short and respects the operating system's reduced-motion setting. Focus outlines are always visible for keyboard navigation.</p>
        </section>

        <section class="section">
          <div class="section-head">
            <div>
              <h2><PlugZap size={15} /> Integrations · {integrations?.server.name ?? activeServer?.name ?? 'No server selected'}</h2>
              <p class="sub">Status comes from the local backend; nothing here fakes a plugin or external service.</p>
            </div>
            {#if activeServer}
              <button class="icon-btn" onclick={() => loadIntegrations(true)} aria-label="Refresh integrations" title="Refresh"><RefreshCw size={14} class={loading ? 'spin' : ''} /></button>
            {/if}
          </div>

          {#if !activeServer}
            <div class="empty"><Info size={16} /><p>Select a server to inspect its integration status.</p></div>
          {:else if error && !integrations}
            <div class="empty error"><AlertTriangle size={16} /><p>{error}</p></div>
          {:else if loading && !integrations}
            <div class="loading"><LoaderCircle size={16} class="spin" /> Checking integrations…</div>
          {:else if integrations}
            <div class="integration-list">
              <div class="integration-row">
                <div class="int-main">
                  <div class="int-title"><strong>Mallard Bridge · console completion</strong>
                    <span class="pill" class:pill-ok={integrations.bridge.available} class:pill-warn={!integrations.bridge.available}>{integrations.bridge.available ? 'Enhanced mode' : 'Basic mode'}</span>
                  </div>
                  <p>{integrations.bridge.reason}. {integrations.bridge.available ? 'Read-only local suggestions are merged with the local command index; commands still execute through Crafty.' : 'Suggestions come from the local version-aware index and the latest live ping sample. Configure a loopback bridge URL and token in the backend environment to enable enhanced completion.'}</p>
                </div>
              </div>

              <div class="integration-row">
                <div class="int-main">
                  <div class="int-title"><strong>OpenMetrics · Prometheus-compatible endpoints</strong><span class="pill pill-ok"><Check size={11} /> Available</span></div>
                  <p>Crafty's authenticated OpenMetrics endpoints remain available and were verified live in this build. Authenticated with the Crafty session or an API token; no Prometheus server is required for daily use.</p>
                  <div class="endpoint-list">
                    {#each integrations.openmetrics as ep (ep.path)}
                      <div class="endpoint">
                        <span class="ep-name">{ep.name}</span>
                        <code>{ep.path}</code>
                        <button class="mini-btn" onclick={() => copyPath(ep.path)} aria-label={`Copy ${ep.path}`} title="Copy path">
                          {#if copied === ep.path}<Check size={12} />{:else}<Copy size={12} />{/if}
                        </button>
                        <span class="ep-scope">{ep.scope}</span>
                      </div>
                    {/each}
                  </div>
                </div>
              </div>

              <div class="integration-row">
                <div class="int-main">
                  <div class="int-title"><strong>Plan · player analytics</strong>
                    <span class="pill" class:pill-ok={integrations.plan.integrated} class:pill-warn={!integrations.plan.integrated}>{integrations.plan.integrated ? 'Integrated' : 'Not connected'}</span>
                  </div>
                  <p>{integrations.plan.reason}.</p>
                </div>
              </div>

              <div class="integration-row">
                <div class="int-main">
                  <div class="int-title"><strong>spark · profiler</strong>
                    <span class="pill" class:pill-warn={!integrations.spark.integrated}>{integrations.spark.integrated ? 'Integrated' : 'Adapter next stage'}</span>
                  </div>
                  <p>{integrations.spark.reason}.</p>
                </div>
              </div>

              <div class="integration-row">
                <div class="int-main">
                  <div class="int-title"><strong>Server plugin jars</strong><span class="pill">{integrations.plugin_jars.length} detected</span></div>
                  {#if integrations.plugin_jars.length === 0}
                    <p>No jar files in the server's <code>plugins/</code> folder. Built-in Paper features such as spark are not listed as plugin jars.</p>
                  {:else}
                    <p class="jar-list mono">{integrations.plugin_jars.join(' · ')}</p>
                  {/if}
                </div>
              </div>
            </div>
          {/if}
        </section>
        {#if me.user.superuser}
          <AppUpdate />
        {/if}
        <section class="section">
          <div class="section-head">
            <div>
              <h2><ShieldCheck size={15} /> Support &amp; diagnostics</h2>
              <p class="sub">Build a bounded support archive from Crafty logs, readable server logs, runtime summary and thread names. Configuration secrets and integration tokens are excluded.</p>
            </div>
          </div>
          {#if me.user.superuser}
            <div class="support-row">
              <button class="btn btn-primary" onclick={downloadSupportLogs} disabled={downloadingSupport}>
                {#if downloadingSupport}<LoaderCircle size={13} class="spin" /> Building archive…{:else}<ExternalLink size={13} /> Download support logs (.zip){/if}
              </button>
              <span class="hint"><Info size={12} /> Each log is tailed/capped (4 MB per file, 35 MB archive). Recorded in Crafty's audit log; no restart or background wait required.</span>
            </div>
          {:else}
            <div class="empty"><Info size={16} /><p>Support log download is limited to superuser accounts (or accounts granted Crafty's general log access setting).</p></div>
          {/if}
        </section>
      </div>

      <aside class="side-col">
        <section class="section">
          <div class="section-head">
            <div>
              <h2><UserRound size={15} /> Account &amp; session</h2>
              <p class="sub">Signed in on this Mallard instance</p>
            </div>
          </div>
          <dl class="facts">
            <div><dt>Username</dt><dd>{me.user.username}</dd></div>
            <div><dt>Account ID</dt><dd class="tabular">{me.user.id}</dd></div>
            <div><dt>Authority</dt><dd>{me.user.superuser ? 'Super user' : 'Role-scoped user'}</dd></div>
            <div><dt>Roles</dt><dd>{me.user.roles.length ? me.user.roles.join(', ') : 'No roles assigned'}</dd></div>
          </dl>
          <button class="btn btn-primary logout-btn" onclick={() => navigate('/mallard/settings/security')}><ShieldCheck size={13} /> Security, MFA &amp; API keys</button>
          <button class="btn logout-btn" onclick={openPasswordModal}><LockKeyhole size={13} /> Change password</button>
          <button class="btn logout-btn" onclick={onLogout}>Sign out of Mallard</button>
        </section>

        <section class="section">
          <div class="section-head">
            <div>
              <h2><ShieldCheck size={15} /> Permissions on {activeServer?.name ?? 'selected server'}</h2>
              <p class="sub">Enforced by the backend on every API call and WebSocket</p>
            </div>
          </div>
          {#if activeServer?.permissions}
            <ul class="perm-list">
              {#each permissionLabels as [key, label, desc] (key)}
                {@const granted = Boolean(activeServer?.permissions?.[key])}
                <li>
                  <span class="perm-state" class:on={granted}>{#if granted}<Check size={12} />{:else}<X size={12} />{/if}</span>
                  <span class="perm-copy"><strong>{label}</strong><small>{desc}</small></span>
                  <span class="perm-word" class:on={granted}>{granted ? 'Allowed' : 'Denied'}</span>
                </li>
              {/each}
            </ul>
          {:else}
            <div class="empty"><Info size={15} /><p>No server selected.</p></div>
          {/if}
        </section>

        {#if me.user.superuser}
          <section class="section">
            <div class="section-head">
              <div>
                <h2><SettingsIcon size={15} /> Administration</h2>
                <p class="sub">Mallard settings for access, audit, retention and panel configuration</p>
              </div>
            </div>
            <div class="admin-list">
              <button class="admin-row" onclick={() => navigate('/mallard/settings/access')}><span><strong>Users &amp; roles</strong><small>Mallard access management (superuser)</small></span><ChevronRight size={13} /></button>
              <button class="admin-row" onclick={() => navigate('/mallard/settings/audit')}><span><strong>Audit log</strong><small>Recorded panel, server and Mallard actions (superuser)</small></span><ChevronRight size={13} /></button>
              <button class="admin-row" onclick={() => navigate('/mallard/settings/alerts')}><span><strong>Retention &amp; alerts</strong><small>Bounded metrics history, alert rules and Discord notifications (superuser)</small></span><ChevronRight size={13} /></button>
              <button class="admin-row" onclick={() => navigate('/mallard/settings/panel')}><span><strong>Panel configuration</strong><small>Panel settings, passkeys, privacy and monitoring defaults</small></span><ChevronRight size={13} /></button>
            </div>
            {#if activeServer}
              <button class="link-btn" onclick={() => navigate(`/mallard/servers/${activeServer.id}/overview`)}>Back to {activeServer.name} Overview</button>
            {/if}
          </section>
        {/if}
      </aside>
    </div>
  </div>
</div>

{#if passwordModal}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closePasswordModal(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="password-modal-title">
      <div class="modal-head">
        <div><h2 id="password-modal-title">Change password</h2><p>{me.user.username} · set a new password for this account</p></div>
        <button class="icon-btn" onclick={closePasswordModal} disabled={passwordSaving} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body" onsubmit={savePassword} novalidate>
        <label class="field">
          <span>New password</span>
          <input bind:this={passwordInputEl} type="password" bind:value={newPassword} minlength="8" autocomplete="new-password" placeholder="At least 8 characters" disabled={passwordSaving} />
        </label>
        <label class="field">
          <span>Confirm new password</span>
          <input type="password" bind:value={confirmPassword} minlength="8" autocomplete="new-password" placeholder="Repeat new password" disabled={passwordSaving} />
          <small>Minimum 8 characters. The password is hashed by the backend and never shown again.</small>
        </label>
        {#if passwordError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{passwordError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closePasswordModal} disabled={passwordSaving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={passwordSaving}>
            {#if passwordSaving}<LoaderCircle size={13} class="spin" /> Saving…{:else}<LockKeyhole size={13} /> Update password{/if}
          </button>
        </div>
      </form>
    </div>
  </div>
{/if}

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1150px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { flex: none; }
  .layout { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 26px; }
  .main-col { min-width: 0; }
  .side-col { min-width: 0; border-left: 1px solid var(--border); padding-left: 22px; }
  .section { padding-bottom: 22px; margin-bottom: 20px; border-bottom: 1px solid var(--border); }
  .section:last-child { border-bottom: none; }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; }
  .theme-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .theme-option { display: flex; align-items: center; gap: 10px; padding: 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); text-align: left; color: var(--text-soft); }
  .theme-option:hover { border-color: var(--border-strong); background: var(--surface-hover); }
  .theme-option.active { border-color: var(--accent-border); box-shadow: 0 0 0 2px var(--accent-soft); }
  .theme-preview { width: 44px; height: 32px; flex: none; border-radius: 5px; border: 1px solid var(--border-strong); padding: 4px; display: grid; grid-template-columns: 12px 1fr; gap: 3px; }
  .theme-preview span { border-radius: 2px; display: block; }
  .theme-preview span:first-child { grid-row: span 2; }
  .dark-prev { background: #0e1211; }
  .dark-prev span { background: #1f2a26; }
  .dark-prev span:first-child { background: #101815; }
  .light-prev { background: #f5f7f6; }
  .light-prev span { background: #dbe3df; }
  .light-prev span:first-child { background: #e8eeeb; }
  .theme-copy { flex: 1; display: grid; gap: 2px; }
  .theme-copy strong { display: inline-flex; align-items: center; gap: 5px; font-size: 12.5px; font-weight: 620; color: var(--text); }
  .theme-copy small { color: var(--muted); font-size: 10.5px; }
  .check { color: var(--accent-bright); flex: none; }
  .hint { display: flex; align-items: flex-start; gap: 6px; margin: 10px 0 0; color: var(--faint); font-size: 11px; line-height: 1.45; }
  .hint :global(svg) { flex: none; margin-top: 1px; }
  .integration-list { display: grid; gap: 1px; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; background: var(--border); }
  .integration-row { padding: 11px 12px; background: var(--surface); }
  .int-title { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
  .int-title strong { font-size: 12.5px; font-weight: 610; color: var(--text); }
  .integration-row p { margin: 5px 0 0; color: var(--muted); font-size: 12px; line-height: 1.55; }
  .integration-row code { font-family: var(--font-mono); font-size: 10.5px; color: var(--text-soft); background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 4px; padding: 1px 4px; }
  .endpoint-list { display: grid; gap: 5px; margin-top: 8px; }
  .endpoint { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; font-size: 11px; color: var(--muted); }
  .ep-name { min-width: 82px; color: var(--text-soft); font-weight: 560; }
  .ep-scope { color: var(--faint); font-size: 10.5px; }
  .mini-btn { display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; border: none; border-radius: 4px; background: transparent; color: var(--muted); }
  .mini-btn:hover { background: var(--surface-hover); color: var(--text); }
  .jar-list { overflow-wrap: anywhere; font-size: 11px; }
  .facts { margin: 0; display: grid; gap: 9px; }
  .facts div { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; font-size: 12px; }
  .facts dt { color: var(--muted); white-space: nowrap; }
  .facts dd { margin: 0; font-weight: 570; text-align: right; color: var(--text-soft); overflow-wrap: anywhere; }
  .logout-btn { margin-top: 12px; width: 100%; }
  .perm-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  .perm-list li { display: flex; align-items: flex-start; gap: 8px; padding: 5px 0; border-bottom: 1px solid var(--border); }
  .perm-list li:last-child { border-bottom: none; }
  .perm-state { width: 20px; height: 20px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 5px; background: var(--surface-active); color: var(--faint); margin-top: 1px; }
  .perm-state.on { background: var(--accent-soft); color: var(--accent-bright); }
  .perm-copy { flex: 1; min-width: 0; display: grid; gap: 1px; }
  .perm-copy strong { font-size: 12px; font-weight: 580; color: var(--text-soft); }
  .perm-copy small { color: var(--faint); font-size: 10.5px; line-height: 1.35; }
  .perm-word { flex: none; font-size: 10.5px; font-weight: 600; color: var(--faint); margin-top: 3px; }
  .perm-word.on { color: var(--accent-bright); }
  .admin-list { display: grid; gap: 4px; margin-bottom: 10px; }
  .admin-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; padding: 7px 8px; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--text-soft); text-align: left; }
  .admin-row:hover { background: var(--surface-hover); border-color: var(--border); }
  .admin-row span { display: grid; gap: 1px; }
  .admin-row strong { font-size: 12px; font-weight: 570; }
  .admin-row small { color: var(--faint); font-size: 10.5px; }
  .admin-row :global(svg) { color: var(--faint); flex: none; }
  .link-btn { display: inline-flex; align-items: center; gap: 5px; border: none; background: transparent; padding: 0; color: var(--accent-bright); font-size: 11.5px; font-weight: 550; }
  .link-btn:hover { text-decoration: underline; text-underline-offset: 2px; }
  .modal-overlay { position: fixed; inset: 0; z-index: 110; display: flex; align-items: flex-start; justify-content: center; padding: 6vh 16px 16px; background: rgba(2, 6, 5, 0.6); backdrop-filter: blur(4px); overflow-y: auto; }
  .modal { width: min(460px, 100%); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 11px; box-shadow: var(--shadow); overflow: hidden; }
  .modal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--border); }
  .modal-head h2 { margin: 0; font-size: 15px; font-weight: 630; }
  .modal-head p { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; }
  .modal-body { padding: 14px 16px 16px; display: grid; gap: 12px; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field input { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; padding-top: 4px; }
  .empty { display: flex; align-items: flex-start; gap: 8px; padding: 12px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); font-size: 12px; }
  .empty.error { border-color: color-mix(in srgb, var(--danger) 35%, transparent); color: var(--danger); }
  .empty p { margin: 0; }
  .support-row { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
  .support-row .hint { margin: 0; flex: 1; min-width: 220px; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 20px 0; color: var(--muted); font-size: 12.5px; }
  @media (max-width: 960px) {
    .layout { grid-template-columns: 1fr; }
    .side-col { border-left: none; border-top: 1px solid var(--border); padding-left: 0; padding-top: 18px; }
  }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .theme-grid { grid-template-columns: 1fr; }
    .modal-overlay { padding: 10px; }
  }
</style>
