<script lang="ts">
  import { onMount } from 'svelte';
  import {
    Activity,
    AlertTriangle,
    BellRing,
    Check,
    Clock3,
    Database,
    Info,
    LoaderCircle,
    LockKeyhole,
    RefreshCw,
    Save,
    Send,
    Settings2,
    ShieldAlert,
    Trash2,
    X
  } from '@lucide/svelte';
  import { api, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { toast } from '../lib/ui.svelte';
  import type { AlertRulesMap, AlertSettingsData, MeData } from '../lib/types';
  import { bytes, formatDateTime, relativeTime } from '../lib/format';

  let { me }: { me: MeData } = $props();

  let data = $state<AlertSettingsData | null>(null);
  let loading = $state(true);
  let denied = $state(false);
  let error = $state('');
  let busy = $state<string | null>(null);

  let retentionDays = $state(30);
  let sampleInterval = $state(30);
  let rules = $state<AlertRulesMap | null>(null);
  let discordEnabled = $state(false);
  let discordUrlInput = $state('');
  let discordError = $state('');
  let rulesError = $state('');
  let retentionError = $state('');

  const ruleOrder = ['server_unavailable', 'high_cpu', 'high_memory', 'low_disk', 'low_tps', 'slow_ticks'];
  const orderedRules = $derived.by(() => {
    if (!rules) return [];
    return ruleOrder.filter((id) => rules?.[id]).map((id) => ({ id, rule: rules![id] }));
  });

  function describeError(err: unknown): string {
    return err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Operation failed';
  }

  function applyData(next: AlertSettingsData) {
    data = next;
    retentionDays = next.config.retention_days;
    sampleInterval = next.config.sample_interval_seconds;
    rules = JSON.parse(JSON.stringify(next.config.rules)) as AlertRulesMap;
    discordEnabled = next.config.discord_enabled;
    discordUrlInput = '';
  }

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      const next = await api<AlertSettingsData>('/alerts/settings');
      applyData(next);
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

  onMount(() => {
    load();
  });

  async function saveRetention(e: SubmitEvent) {
    e.preventDefault();
    if (busy || !data) return;
    retentionError = '';
    const rd = Number(retentionDays);
    const si = Number(sampleInterval);
    if (!Number.isInteger(rd) || rd < 1 || rd > 90) {
      retentionError = 'Retention must be between 1 and 90 days.';
      return;
    }
    if (!Number.isInteger(si) || si < 2 || si > 300) {
      retentionError = 'Sample interval must be between 2 and 300 seconds.';
      return;
    }
    busy = 'retention';
    try {
      const next = await api<AlertSettingsData>('/alerts/settings', {
        method: 'PATCH',
        body: JSON.stringify({ retention_days: rd, sample_interval_seconds: si })
      });
      applyData(next);
      toast('Retention policy saved', 'success');
    } catch (err) {
      retentionError = describeError(err);
    } finally {
      busy = null;
    }
  }

  async function saveRules(e: SubmitEvent) {
    e.preventDefault();
    if (busy || !rules) return;
    rulesError = '';
    const payload: Record<string, Record<string, unknown>> = {};
    for (const [id, rule] of Object.entries(rules)) {
      const entry: Record<string, unknown> = {
        enabled: Boolean(rule.enabled),
        duration_seconds: Number(rule.duration_seconds),
        cooldown_seconds: Number(rule.cooldown_seconds),
        recovery_message: rule.recovery_message ?? ''
      };
      if (id === 'server_unavailable') entry.threshold = null;
      else entry.threshold = Number(rule.threshold);
      if (id !== 'server_unavailable' && !Number.isFinite(entry.threshold as number)) {
        rulesError = `${rule.label}: enter a numeric threshold.`;
        return;
      }
      payload[id] = entry;
    }
    busy = 'rules';
    try {
      const next = await api<AlertSettingsData>('/alerts/settings', {
        method: 'PATCH',
        body: JSON.stringify({ rules: payload })
      });
      applyData(next);
      toast('Alert rules saved', 'success');
    } catch (err) {
      rulesError = describeError(err);
    } finally {
      busy = null;
    }
  }

  async function saveDiscord(clear = false) {
    if (busy || !data) return;
    discordError = '';
    const body: Record<string, unknown> = { discord_enabled: discordEnabled };
    if (clear) {
      body.discord_webhook_url = '';
    } else if (discordUrlInput.trim()) {
      body.discord_webhook_url = discordUrlInput.trim();
    }
    busy = 'discord';
    try {
      const next = await api<AlertSettingsData>('/alerts/settings', {
        method: 'PATCH',
        body: JSON.stringify(body)
      });
      applyData(next);
      toast(clear ? 'Discord webhook cleared' : 'Discord notification settings saved', 'success');
    } catch (err) {
      discordError = describeError(err);
    } finally {
      busy = null;
    }
  }

  async function testDiscord() {
    if (busy) return;
    busy = 'test';
    try {
      await api('/alerts/test-discord', { method: 'POST' });
      toast('Test notification sent to Discord webhook', 'success');
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      busy = null;
    }
  }

  async function collectNow() {
    if (busy) return;
    busy = 'collect';
    try {
      await api('/alerts/collect', { method: 'POST' });
      toast('Metrics sample collected and rules evaluated', 'success');
      await load(true);
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      busy = null;
    }
  }

  async function saveRuleField(ruleId: string) {
    if (!rules) return;
    const rule = rules[ruleId];
    const body = {
      rules: {
        [ruleId]: {
          enabled: Boolean(rule.enabled),
          threshold: ruleId === 'server_unavailable' ? null : Number(rule.threshold),
          duration_seconds: Number(rule.duration_seconds),
          cooldown_seconds: Number(rule.cooldown_seconds),
          recovery_message: rule.recovery_message ?? ''
        }
      }
    };
    busy = `rule:${ruleId}`;
    rulesError = '';
    try {
      const next = await api<AlertSettingsData>('/alerts/settings', {
        method: 'PATCH',
        body: JSON.stringify(body)
      });
      applyData(next);
      toast(`${rule.label} rule saved`, 'success');
    } catch (err) {
      rulesError = describeError(err);
    } finally {
      busy = null;
    }
  }
</script>

<svelte:head><title>Retention &amp; alerts · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Retention &amp; alerts</h1>
          <span class="pill">Superuser</span>
          {#if data}<span class="pill">{data.stats.host_samples} host · {data.stats.server_samples} server samples</span>{/if}
        </div>
        <p class="head-sub">Bounded local metric retention in a separate SQLite store, configurable alert rules with minimum durations/cooldowns/recovery messages, and optional Discord notifications</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh monitoring settings" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => navigate('/mallard/settings')}>Back to Settings</button>
      </div>
    </header>

    {#if denied}
      <div class="state"><LockKeyhole size={22} /><h2>Superuser access required</h2><p>Retention and alert configuration is limited to superuser accounts. Active alert events for your servers still appear on Overview.</p><button class="btn" onclick={() => navigate('/mallard/settings')}>Back to Settings</button></div>
    {:else if error && !data}
      <div class="state"><AlertTriangle size={22} /><h2>Could not load retention and alerts</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading monitoring settings…</div>
    {:else if data}
      <div class="info-banner"><Database size={15} /><span>Collector samples host CPU, memory, disk, disk I/O and network rates and every defined server process plus Paper telemetry when the bridge is live; bounded history is stored separately from Crafty's operational records in <code>app/config/db/mallard_metrics.sqlite</code> and pruned by age and row caps. No Prometheus or Grafana server is required. Alert settings are audit-logged; webhook URLs are write-only secrets.</span></div>

      {#if data.active.length > 0}
        <section class="section">
          <div class="section-head">
            <div><h2><BellRing size={15} /> Active alerts <span class="count-pill warn">{data.active.length}</span></h2><p class="sub">Rules currently firing from real collected samples; resolved events stay in the timeline below.</p></div>
          </div>
          <div class="active-list">
            {#each data.active as alert (alert.key)}
              <div class="active-card">
                <AlertTriangle size={15} />
                <div>
                  <strong>{alert.label}</strong>
                  <p>{alert.message}</p>
                  <small>Active since {formatDateTime(alert.since)} · last value {alert.value ?? 'n/a'}</small>
                </div>
              </div>
            {/each}
          </div>
        </section>
      {/if}

      <section class="section">
        <div class="section-head">
          <div><h2><Activity size={15} /> Retention store</h2><p class="sub">Collector samples host and every defined server, evaluates alert rules and prunes old rows automatically.</p></div>
          <button class="btn" onclick={collectNow} disabled={busy !== null}>{#if busy === 'collect'}<LoaderCircle size={13} class="spin" /> Collecting…{:else}<RefreshCw size={13} /> Collect sample now{/if}</button>
        </div>
        <div class="stat-grid">
          <div class="stat"><span>Host samples</span><strong class="tabular">{data.stats.host_samples}</strong></div>
          <div class="stat"><span>Server samples</span><strong class="tabular">{data.stats.server_samples}</strong></div>
          <div class="stat"><span>Alert events</span><strong class="tabular">{data.stats.event_count}</strong></div>
          <div class="stat"><span>Database size</span><strong class="tabular">{bytes(data.stats.db_bytes)}</strong></div>
          <div class="stat"><span>Oldest sample</span><strong class="small">{data.stats.oldest_sample ? formatDateTime(data.stats.oldest_sample) : 'None yet'}</strong></div>
          <div class="stat"><span>Newest sample</span><strong class="small">{data.stats.newest_sample ? relativeTime(data.stats.newest_sample) : 'None yet'}</strong></div>
          <div class="stat"><span>Collector</span><strong><span class="pill" class:pill-ok={data.stats.collector_alive} class:pill-warn={!data.stats.collector_alive}>{data.stats.collector_alive ? 'Running' : 'Stopped'}</span></strong></div>
        </div>
        <form class="policy-form" onsubmit={saveRetention}>
          <div class="form-grid">
            <label class="field">
              <span>Retention (days, 1–90)</span>
              <input type="number" min="1" max="90" bind:value={retentionDays} disabled={busy !== null} />
              <small>Samples and events older than this are deleted; default 30 days supports the 30d range.</small>
            </label>
            <label class="field">
              <span>Sample interval (seconds, 2–300)</span>
              <input type="number" min="2" max="300" bind:value={sampleInterval} disabled={busy !== null} />
              <small>Default 30s. Row caps (120k per host/server, 5k events) bound disk use even at short intervals.</small>
            </label>
          </div>
          {#if retentionError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{retentionError}</span></div>{/if}
          <div class="form-actions">
            <span class="hint"><Info size={12} /> History ranges exposed: {data.ranges.join(', ')}.</span>
            <button type="submit" class="btn btn-primary" disabled={busy !== null}>{#if busy === 'retention'}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save retention{/if}</button>
          </div>
        </form>
      </section>

      <section class="section">
        <div class="section-head">
          <div><h2><Settings2 size={15} /> Alert rules</h2><p class="sub">A rule first fires after the condition persists for its minimum duration; repeat notices respect the cooldown; recovery emits a resolved event with the configured message.</p></div>
        </div>
        <form onsubmit={saveRules} class="rules-form">
          <div class="rule-list">
            {#each orderedRules as item (item.id)}
              {@const rule = item.rule}
              <article class="rule-card" class:disabled={!rule.enabled}>
                <div class="rule-head">
                  <label class="rule-toggle">
                    <input type="checkbox" bind:checked={rule.enabled} disabled={busy !== null} />
                    <span><strong>{rule.label}</strong><small>{rule.description}</small></span>
                  </label>
                  <span class="pill" class:pill-ok={rule.enabled} class:pill-warn={!rule.enabled}>{rule.enabled ? 'Enabled' : 'Disabled'}</span>
                </div>
                <div class="rule-grid">
                  {#if rule.threshold !== null}
                    <label class="field">
                      <span>Threshold ({rule.unit || 'value'})</span>
                      <input type="number" step="0.1" bind:value={rule.threshold} disabled={busy !== null || !rule.enabled} />
                    </label>
                  {:else}
                    <div class="field"><span>Threshold</span><div class="static-value">Condition is “down or crashed”</div></div>
                  {/if}
                  <label class="field">
                    <span>Minimum duration (s)</span>
                    <input type="number" min="0" max="86400" bind:value={rule.duration_seconds} disabled={busy !== null || !rule.enabled} />
                  </label>
                  <label class="field">
                    <span>Cooldown (s)</span>
                    <input type="number" min="0" max="86400" bind:value={rule.cooldown_seconds} disabled={busy !== null || !rule.enabled} />
                  </label>
                </div>
                <label class="field">
                  <span>Recovery message</span>
                  <input type="text" maxlength="256" bind:value={rule.recovery_message} disabled={busy !== null || !rule.enabled} />
                </label>
                <div class="rule-foot">
                  {#if item.id === 'low_tps'}
                    <span class="hint"><Info size={12} /> Waits for Paper TPS telemetry when the bridge is unavailable; applies the threshold once live Paper telemetry reports 1-minute TPS — never fabricates values.</span>
                  {:else if item.id === 'slow_ticks'}
                    <span class="hint"><Info size={12} /> Waits for TPS/MSPT telemetry when the bridge is unavailable; applies the threshold once live Paper telemetry reports MSPT — never fabricates values.</span>
                  {:else}
                    <span></span>
                  {/if}
                  <button type="button" class="btn small" onclick={() => saveRuleField(item.id)} disabled={busy !== null}>{#if busy === `rule:${item.id}`}<LoaderCircle size={12} class="spin" /> Saving…{:else}<Save size={12} /> Save rule{/if}</button>
                </div>
              </article>
            {/each}
          </div>
          {#if rulesError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{rulesError}</span></div>{/if}
          <div class="form-actions">
            <span class="hint"><Info size={12} /> Saving all rules also persists per-rule field edits made in this form.</span>
            <button type="submit" class="btn btn-primary" disabled={busy !== null}>{#if busy === 'rules'}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save all rules{/if}</button>
          </div>
        </form>
      </section>

      <section class="section">
        <div class="section-head">
          <div><h2><Send size={15} /> Discord notifications</h2><p class="sub">Optional outbound webhook delivering firing and resolved alert text. It never receives credentials, webhook URLs or integration secrets.</p></div>
          {#if data.config.has_discord_webhook}<span class="pill" class:pill-ok={data.config.discord_enabled}>{data.config.discord_enabled ? 'Enabled' : 'Configured · disabled'}</span>{:else}<span class="pill">Not configured</span>{/if}
        </div>
        <div class="discord-grid">
          <div class="discord-form">
            <label class="check-row">
              <input type="checkbox" bind:checked={discordEnabled} disabled={busy !== null} />
              <span><strong>Send firing/resolved alerts to Discord</strong><small>Testing the webhook works even before enabling delivery.</small></span>
            </label>
            <label class="field">
              <span>Discord webhook URL (write-only)</span>
              <input type="password" class="mono" bind:value={discordUrlInput} placeholder={data.config.has_discord_webhook ? `Stored · ${data.config.discord_webhook_url_masked} — type to replace` : 'https://discord.com/api/webhooks/…'} disabled={busy !== null} autocomplete="new-password" spellcheck="false" />
              <small>Current stored URL: <span class="mono">{data.config.discord_webhook_url_masked || 'not set'}</span>. The full secret URL is never returned by the API or written to the audit log.</small>
            </label>
            {#if discordError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{discordError}</span></div>{/if}
            <div class="form-actions">
              {#if data.config.has_discord_webhook}
                <button type="button" class="btn btn-danger" onclick={() => saveDiscord(true)} disabled={busy !== null}><Trash2 size={13} /> Clear webhook</button>
              {/if}
              <span class="spacer"></span>
              <button type="button" class="btn" onclick={testDiscord} disabled={busy !== null || !data.config.has_discord_webhook}>{#if busy === 'test'}<LoaderCircle size={13} class="spin" /> Sending…{:else}<Send size={13} /> Send test alert{/if}</button>
              <button type="button" class="btn btn-primary" onclick={() => saveDiscord(false)} disabled={busy !== null}>{#if busy === 'discord'}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save Discord{/if}</button>
            </div>
          </div>
          <div class="discord-side">
            <h3>Event timeline</h3>
            {#if data.recent_events.length === 0}
              <div class="empty compact"><BellRing size={16} /><div><strong>No alert events yet</strong><p>Firing and resolved events appear here as rules evaluate real samples.</p></div></div>
            {:else}
              <div class="event-table-wrap scroll-thin">
                <table class="event-table">
                  <thead><tr><th>Time</th><th>Event</th><th>Message</th><th>Discord</th></tr></thead>
                  <tbody>
                    {#each data.recent_events as ev (ev.id)}
                      <tr>
                        <td class="time">{formatDateTime(ev.time)}</td>
                        <td><span class="pill" class:pill-danger={ev.kind === 'firing'} class:pill-ok={ev.kind === 'resolved'}>{ev.kind}</span></td>
                        <td class="msg">{ev.message}</td>
                        <td><span class="pill tiny">{ev.discord_status}</span></td>
                      </tr>
                    {/each}
                  </tbody>
                </table>
              </div>
            {/if}
          </div>
        </div>
      </section>

      <p class="footer-note">Mallard's collector runs inside the backend process and stores bounded history in a separate SQLite file. Removing the file resets retention history and alert event state; configuration stays in <code>app/config/mallard_alerts.json</code>. External notifications require an independent observer if the entire host loses power or connectivity.</p>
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
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .info-banner { display: flex; align-items: flex-start; gap: 8px; padding: 9px 11px; margin-bottom: 14px; border: 1px solid color-mix(in srgb, var(--info) 28%, transparent); border-radius: 8px; background: var(--info-soft); color: var(--info); font-size: 11.5px; line-height: 1.5; }
  .info-banner :global(svg) { flex: none; margin-top: 1px; }
  .info-banner code, .footer-note code { font-family: var(--font-mono); font-size: 10.5px; }
  .section { padding-bottom: 20px; margin-bottom: 18px; border-bottom: 1px solid var(--border); }
  .section:last-of-type { border-bottom: none; }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13.5px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  h3 { margin: 0 0 8px; font-size: 12px; font-weight: 610; color: var(--text-soft); }
  .count-pill { padding: 1px 6px; border-radius: 999px; background: var(--surface-active); color: var(--muted); font-size: 10.5px; font-weight: 600; }
  .count-pill.warn { background: var(--warn-soft); color: var(--warn); }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .active-list { display: grid; gap: 7px; }
  .active-card { display: flex; align-items: flex-start; gap: 8px; padding: 9px 10px; border: 1px solid color-mix(in srgb, var(--warning) 32%, transparent); border-radius: 8px; background: color-mix(in srgb, var(--warning) 9%, transparent); }
  .active-card :global(svg) { flex: none; margin-top: 2px; color: var(--warning); }
  .active-card div { display: grid; gap: 2px; }
  .active-card strong { font-size: 12px; font-weight: 600; color: var(--text); }
  .active-card p { margin: 0; font-size: 11.5px; color: var(--text-soft); line-height: 1.45; }
  .active-card small { color: var(--faint); font-size: 10.5px; }
  .stat-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 7px; margin-bottom: 12px; }
  .stat { display: grid; gap: 3px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 7px; background: var(--surface); min-width: 0; }
  .stat span { color: var(--faint); font-size: 10px; }
  .stat strong { font-size: 14px; font-weight: 620; color: var(--text-soft); line-height: 1.25; overflow-wrap: anywhere; }
  .stat strong.small { font-size: 11px; font-weight: 560; }
  .policy-form, .rules-form, .discord-form { display: grid; gap: 10px; }
  .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field input, .field select { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field input:disabled { opacity: 0.55; }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.45; }
  .static-value { height: 34px; display: flex; align-items: center; padding: 0 9px; border: 1px dashed var(--border); border-radius: 6px; color: var(--muted); font-size: 11px; font-weight: 450; }
  .form-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
  .spacer { flex: 1; }
  .hint { display: flex; align-items: flex-start; gap: 5px; margin: 0; color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .hint :global(svg) { flex: none; margin-top: 1px; }
  .rule-list { display: grid; gap: 8px; }
  .rule-card { display: grid; gap: 8px; padding: 10px 11px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
  .rule-card.disabled { opacity: 0.72; }
  .rule-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
  .rule-toggle { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; }
  .rule-toggle input { margin-top: 3px; accent-color: var(--accent); }
  .rule-toggle span { display: grid; gap: 2px; }
  .rule-toggle strong { font-size: 12.5px; font-weight: 610; color: var(--text); }
  .rule-toggle small { color: var(--muted); font-size: 11px; line-height: 1.4; }
  .rule-grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; }
  .rule-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { margin-top: 2px; accent-color: var(--accent); }
  .check-row span { display: grid; gap: 1px; }
  .check-row strong { font-weight: 570; }
  .check-row small { color: var(--faint); font-size: 10.5px; }
  .discord-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 18px; }
  .discord-side { min-width: 0; border-left: 1px solid var(--border); padding-left: 18px; }
  .event-table-wrap { border: 1px solid var(--border); border-radius: 7px; overflow-x: auto; background: var(--surface); }
  .event-table { width: 100%; border-collapse: collapse; font-size: 11px; }
  .event-table th { text-align: left; padding: 6px 8px; color: var(--faint); font-size: 9.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; border-bottom: 1px solid var(--border); white-space: nowrap; }
  .event-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }
  .event-table tr:last-child td { border-bottom: none; }
  .event-table .time { color: var(--muted); white-space: nowrap; font-size: 10.5px; }
  .event-table .msg { color: var(--text-soft); line-height: 1.4; min-width: 160px; overflow-wrap: anywhere; }
  .pill.tiny { padding: 0 4px; font-size: 9px; }
  .pill-danger { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 35%, transparent); background: var(--danger-soft); }
  .empty { display: flex; align-items: flex-start; gap: 8px; padding: 11px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .empty.compact { padding: 9px 10px; }
  .empty :global(svg) { flex: none; color: var(--faint); margin-top: 1px; }
  .empty strong { display: block; color: var(--text-soft); font-size: 11.5px; }
  .empty p { margin: 2px 0 0; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .state { margin: 44px auto; max-width: 440px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  .footer-note { margin: 12px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  @media (max-width: 980px) {
    .stat-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .discord-grid { grid-template-columns: 1fr; }
    .discord-side { border-left: none; border-top: 1px solid var(--border); padding-left: 0; padding-top: 14px; }
  }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head, .section-head { flex-direction: column; gap: 10px; }
    .form-grid, .rule-grid { grid-template-columns: 1fr; }
    .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
</style>
