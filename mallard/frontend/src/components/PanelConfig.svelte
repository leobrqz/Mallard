<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    ArrowLeft,
    Info,
    LoaderCircle,
    LockKeyhole,
    RefreshCw,
    Save
  } from '@lucide/svelte';
  import { api, apiV2, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { toast } from '../lib/ui.svelte';
  import type { MeData, PanelConfigData } from '../lib/types';

  let { me }: { me: MeData } = $props();

  type FieldType = 'bool' | 'int' | 'text' | 'list';
  interface FieldDef {
    key: string;
    label: string;
    type: FieldType;
    default: boolean | number | string | string[];
    min?: number;
    max?: number;
    maxlength?: number;
    placeholder?: string;
    note?: string;
    full?: boolean;
    warning?: boolean;
  }
  interface SectionDef {
    id: string;
    title: string;
    description: string;
    note?: string;
    fields: FieldDef[];
  }

  const SECTIONS: SectionDef[] = [
    {
      id: 'general',
      title: 'General',
      description: 'Panel address and update catalogue used across Mallard.',
      fields: [
        {
          key: 'base_url',
          label: 'Base URL',
          type: 'text',
          default: 'localhost:8443',
          placeholder: 'localhost:8443',
          note: 'Hostname and port used to build passkey RP ID/origin and links; e.g. localhost:8443',
          full: true
        },
        {
          key: 'big_bucket_repo',
          label: 'Big bucket repository',
          type: 'text',
          default: 'https://jars.arcadiatech.org',
          placeholder: 'https://jars.arcadiatech.org',
          note: 'Catalogue URL used for server builds and executable updates.',
          full: true
        },
        {
          key: 'show_errors',
          label: 'Show detailed errors',
          type: 'bool',
          default: true,
          note: 'Include backend error details in API responses when requests fail.'
        }
      ]
    },
    {
      id: 'security',
      title: 'Security & passkeys',
      description: 'Authentication, passkeys, sessions and login throttling.',
      fields: [
        {
          key: 'enable_passkey_auth',
          label: 'Enable passkey authentication',
          type: 'bool',
          default: false,
          note: 'Allow WebAuthn passkey sign-in and passkey registration for accounts.'
        },
        {
          key: 'passkey_rp_name',
          label: 'Passkey RP name',
          type: 'text',
          default: 'Mallard',
          maxlength: 64,
          placeholder: 'Mallard',
          note: 'Relying party name shown by browsers during passkey prompts (max 64 characters).'
        },
        {
          key: 'superMFA',
          label: 'Require MFA for superusers',
          type: 'bool',
          default: false,
          note: 'Superuser accounts must have an MFA method configured to sign in.'
        },
        {
          key: 'cookie_expire',
          label: 'Session cookie lifetime (days)',
          type: 'int',
          default: 30,
          min: 1,
          max: 365,
          note: 'Days before a sign-in cookie expires.'
        },
        {
          key: 'max_login_attempts',
          label: 'Maximum login attempts',
          type: 'int',
          default: 3,
          min: 1,
          max: 100,
          note: 'Failed attempts allowed before authentication throttling activates.'
        },
        {
          key: 'enable_otp_skew',
          label: 'Allow OTP time skew',
          type: 'bool',
          default: false,
          note: 'Accept adjacent 30-second TOTP windows to tolerate small clock drift.'
        },
        {
          key: 'reset_secrets_on_next_boot',
          label: 'Reset secrets on next boot',
          type: 'bool',
          default: false,
          warning: true,
          note: 'Rotates signing secrets on the next backend start, invalidating current sessions and API tokens.'
        },
        {
          key: 'trusted_proxies',
          label: 'Trusted proxies',
          type: 'list',
          default: [],
          placeholder: '127.0.0.1, 10.0.0.1',
          note: 'Comma-separated IP addresses or proxies trusted to set forwarded client headers.',
          full: true
        }
      ]
    },
    {
      id: 'privacy',
      title: 'Privacy',
      description: 'Controls that affect what signed-in users can access or share.',
      note: 'Privacy controls apply immediately to new requests and are recorded in the audit log when changed.',
      fields: [
        {
          key: 'general_user_log_access',
          label: 'Allow signed-in non-superusers to download support logs',
          type: 'bool',
          default: false,
          note: 'Lets non-superuser accounts download the support diagnostics archive.'
        },
        {
          key: 'enable_user_self_delete',
          label: 'Allow users to delete their own account',
          type: 'bool',
          default: false,
          note: 'Lets signed-in users permanently delete their own account from Security.'
        },
        {
          key: 'allow_nsfw_profile_pictures',
          label: 'Allow NSFW profile pictures',
          type: 'bool',
          default: false,
          note: 'Permit profile pictures that are not safe for work.'
        }
      ]
    },
    {
      id: 'logs',
      title: 'Logs & monitoring',
      description: 'Console buffers, audit log bounds, history retention and statistics sampling.',
      fields: [
        {
          key: 'max_log_lines',
          label: 'Maximum log lines',
          type: 'int',
          default: 700,
          min: 100,
          max: 10000,
          note: 'Maximum console/log lines retained per server buffer.'
        },
        {
          key: 'max_audit_entries',
          label: 'Maximum audit entries',
          type: 'int',
          default: 300,
          min: 10,
          max: 100000,
          note: 'Maximum entries kept for the audit log view.'
        },
        {
          key: 'virtual_terminal_lines',
          label: 'Virtual terminal lines',
          type: 'int',
          default: 70,
          min: 10,
          max: 1000,
          note: 'Scrollback lines shown by the live virtual terminal.'
        },
        {
          key: 'history_max_age',
          label: 'History retention (days)',
          type: 'int',
          default: 7,
          min: 1,
          max: 365,
          note: 'Days of Crafty statistics history kept on disk.'
        },
        {
          key: 'crafty_logs_delete_after_days',
          label: 'Crafty log retention (days)',
          type: 'int',
          default: 0,
          min: 0,
          max: 3650,
          note: 'Delete rotated Crafty logs older than this many days; 0 keeps them.'
        },
        {
          key: 'stats_update_frequency_seconds',
          label: 'Stats update frequency (seconds)',
          type: 'int',
          default: 30,
          min: 5,
          max: 600,
          note: 'How often server statistics are sampled.'
        },
        {
          key: 'dir_size_poll_freq_minutes',
          label: 'Directory size poll frequency (minutes)',
          type: 'int',
          default: 5,
          min: 1,
          max: 1440,
          note: 'How often server directory sizes are recalculated.'
        },
        {
          key: 'sampling_fallback_divisor',
          label: 'Sampling fallback divisor',
          type: 'int',
          default: 12,
          min: 1,
          max: 1000,
          note: 'Divisor used for history buckets outside configured sampling tiers.'
        },
        {
          key: 'keywords',
          label: 'Console highlight keywords',
          type: 'list',
          default: ['help', 'chunk'],
          placeholder: 'help, chunk',
          note: 'Comma-separated words highlighted in console output.',
          full: true
        },
        {
          key: 'ansi_terminal_colors',
          label: 'ANSI terminal colors',
          type: 'bool',
          default: true,
          note: 'Render ANSI color sequences from server logs.'
        },
        {
          key: 'ansi_terminal_prefix_colors',
          label: 'ANSI terminal prefix colors',
          type: 'bool',
          default: true,
          note: 'Apply ANSI colors to log line prefixes.'
        },
        {
          key: 'terminal_clickable_links',
          label: 'Clickable terminal links',
          type: 'bool',
          default: true,
          note: 'Turn URLs found in log lines into clickable links.'
        }
      ]
    }
  ];

  const ALL_FIELDS: FieldDef[] = SECTIONS.flatMap((section) => section.fields);

  let form = $state<Record<string, any>>({});
  let original = $state<Record<string, any>>({});
  let rawConfig = $state<Record<string, any>>({});
  let loading = $state(true);
  let saving = $state(false);
  let denied = $state(false);
  let loadError = $state('');
  let formError = $state('');
  let hasLoaded = $state(false);

  function toEditable(def: FieldDef, value: unknown): any {
    if (def.type === 'bool') return Boolean(value);
    if (def.type === 'int') return typeof value === 'number' ? value : Number(value ?? def.default);
    if (def.type === 'list') return Array.isArray(value) ? value.join(', ') : typeof value === 'string' ? value : '';
    return value === null || value === undefined ? String(def.default) : String(value);
  }

  function fromEditable(def: FieldDef, value: any): any {
    if (def.type === 'bool') return Boolean(value);
    if (def.type === 'int') {
      if (value === '' || value === null || value === undefined) return Number.NaN;
      return Number(value);
    }
    if (def.type === 'list') {
      return String(value ?? '')
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean);
    }
    return String(value ?? '').trim();
  }

  function applyConfig(config: Record<string, any>) {
    const nextForm: Record<string, any> = {};
    const nextOriginal: Record<string, any> = {};
    for (const def of ALL_FIELDS) {
      const raw = config[def.key];
      const editable = toEditable(def, raw === undefined || raw === null ? def.default : raw);
      nextForm[def.key] = editable;
      nextOriginal[def.key] = editable;
    }
    form = nextForm;
    original = nextOriginal;
    rawConfig = config;
  }

  const changes = $derived.by(() => {
    const out: Record<string, any> = {};
    for (const def of ALL_FIELDS) {
      const current = fromEditable(def, form[def.key]);
      const before = fromEditable(def, original[def.key]);
      if (Array.isArray(current) || Array.isArray(before)) {
        if (JSON.stringify(current) !== JSON.stringify(before)) out[def.key] = current;
      } else if (typeof current === 'number' && typeof before === 'number') {
        if (!Object.is(current, before)) out[def.key] = current;
      } else if (current !== before) {
        out[def.key] = current;
      }
    }
    return out;
  });
  const dirty = $derived(Object.keys(changes).length > 0);
  const changeCount = $derived(Object.keys(changes).length);

  const readOnlySummary = $derived.by(() => {
    const keys = ['time_range_presets', 'sampling_tiers', 'silent_notif_fields', 'disabled_language_files'];
    const out: Record<string, unknown> = {};
    for (const key of keys) {
      if (rawConfig[key] !== undefined) out[key] = rawConfig[key];
    }
    return out;
  });

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      const data = await api<PanelConfigData>('/settings/panel');
      const config = data?.config && typeof data.config === 'object' ? data.config : {};
      applyConfig(config);
      denied = false;
      loadError = '';
      formError = '';
      hasLoaded = true;
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 403) {
        denied = true;
      } else if (!hasLoaded) {
        loadError = err instanceof Error ? err.message : 'Could not load panel configuration';
      } else {
        formError = err instanceof Error ? err.message : 'Could not refresh panel configuration';
      }
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void load();
  });

  function resetChanges() {
    if (saving) return;
    applyConfig(rawConfig);
    formError = '';
  }

  function validateForm(): string {
    const baseUrl = String(form.base_url ?? '').trim();
    if (!baseUrl) return 'Base URL is required.';
    if (!/^(?:(?:\d{1,3}\.){3}\d{1,3}|(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}|localhost)(?::\d{1,5})?$/.test(baseUrl)) {
      return 'Base URL must be a hostname or IP with an optional port, without scheme or path (e.g. localhost:8443).';
    }
    const rpName = String(form.passkey_rp_name ?? '').trim();
    if (!rpName) return 'Passkey RP name is required.';
    if (rpName.length > 64) return 'Passkey RP name must be 64 characters or fewer.';
    for (const def of ALL_FIELDS) {
      if (def.type !== 'int') continue;
      const value = fromEditable(def, form[def.key]);
      if (!Number.isFinite(value) || !Number.isInteger(value)) return `${def.label} must be a whole number.`;
      if (def.min !== undefined && value < def.min) return `${def.label} must be at least ${def.min}.`;
      if (def.max !== undefined && value > def.max) return `${def.label} must be at most ${def.max}.`;
    }
    return '';
  }

  async function save() {
    if (saving || !dirty) return;
    formError = '';
    const validation = validateForm();
    if (validation) {
      formError = validation;
      return;
    }
    const payload = changes;
    if (!Object.keys(payload).length) return;
    saving = true;
    try {
      await apiV2('/crafty/config/', {
        method: 'PATCH',
        body: JSON.stringify(payload)
      });
      toast('Panel configuration saved', 'success');
      await load(true);
    } catch (err) {
      formError = err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Could not save panel configuration';
    } finally {
      saving = false;
    }
  }
</script>

<svelte:head><title>Panel configuration · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div class="head-title">
        <button class="btn back-btn" onclick={() => navigate('/mallard/settings')}><ArrowLeft size={13} /> Back to Settings</button>
        <div>
          <div class="title-line">
            <h1>Panel configuration</h1>
            <span class="pill">Superuser</span>
          </div>
          <p class="head-sub">Panel settings, passkeys, privacy and monitoring defaults stored in the panel configuration.</p>
        </div>
      </div>
      {#if !denied && !loadError}
        <div class="head-actions">
          <button
            class="icon-btn"
            onclick={() => load(true)}
            disabled={loading || saving}
            aria-label="Refresh panel configuration"
            title="Refresh panel configuration"
          >
            <RefreshCw size={15} class={loading ? 'spin' : ''} />
          </button>
          <button class="btn btn-primary save-btn" onclick={save} disabled={!dirty || saving || loading}>
            {#if saving}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> Save changes{/if}
          </button>
        </div>
      {/if}
    </header>

    {#if loading && !hasLoaded && !denied}
      <div class="loading-state" role="status" aria-live="polite">
        <LoaderCircle size={18} class="spin" />
        <span>Loading panel configuration…</span>
      </div>
    {:else if denied}
      <div class="center-state">
        <div class="state-icon"><LockKeyhole size={22} /></div>
        <h2>Superuser access required</h2>
        <p>Panel configuration is limited to superuser accounts. Ask a superuser to change panel settings.</p>
      </div>
    {:else if loadError && !hasLoaded}
      <div class="center-state">
        <div class="state-icon error"><AlertTriangle size={22} /></div>
        <h2>Could not load panel configuration</h2>
        <p>{loadError}</p>
        <button class="btn" onclick={() => load()}><RefreshCw size={13} /> Try again</button>
      </div>
    {:else if hasLoaded}
      {#if dirty}
        <div class="dirty-banner" role="status">
          <span><Info size={14} /> You have {changeCount} unsaved change{changeCount === 1 ? '' : 's'}</span>
          <button class="btn small" onclick={resetChanges} disabled={saving}>Reset changes</button>
        </div>
      {/if}
      {#if formError}
        <div class="form-error" role="alert"><AlertTriangle size={14} /><span>{formError}</span></div>
      {/if}

      <form class="config-form" onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
        {#each SECTIONS as section (section.id)}
          <section class="form-card" aria-labelledby={`panel-section-${section.id}`}>
            <div class="card-head">
              <div>
                <h2 id={`panel-section-${section.id}`}>{section.title}</h2>
                <p>{section.description}</p>
              </div>
            </div>
            {#if section.id === 'security'}
              <div class="info-note">
                Passkey changes take effect immediately; ensure base_url matches the address you use in the browser (e.g. 127.0.0.1:8443) so WebAuthn origin checks pass.
              </div>
            {/if}
            {#if section.note}
              <p class="section-note">{section.note}</p>
            {/if}
            <div class="fields-grid">
              {#each section.fields as field (field.key)}
                {#if field.type === 'bool'}
                  <label class="check-row" class:span-2={field.full}>
                    <input type="checkbox" name={field.key} bind:checked={form[field.key]} disabled={saving} />
                    <span>
                      <strong class:warn-text={field.warning}>{field.label}</strong>
                      {#if field.note}<small>{field.note}</small>{/if}
                    </span>
                  </label>
                {:else if field.type === 'int'}
                  <label class="field" class:span-2={field.full}>
                    <span>{field.label}</span>
                    <input
                      type="number"
                      name={field.key}
                      bind:value={form[field.key]}
                      min={field.min}
                      max={field.max}
                      step="1"
                      disabled={saving}
                    />
                    {#if field.note || (field.min !== undefined && field.max !== undefined)}
                      <small>
                        {field.note}
                        {#if field.min !== undefined && field.max !== undefined}Range {field.min}-{field.max}.{/if}
                      </small>
                    {/if}
                  </label>
                {:else if field.type === 'list'}
                  <label class="field" class:span-2={field.full}>
                    <span>{field.label}</span>
                    <input
                      type="text"
                      name={field.key}
                      bind:value={form[field.key]}
                      placeholder={field.placeholder}
                      disabled={saving}
                      autocomplete="off"
                      spellcheck="false"
                    />
                    {#if field.note}<small>{field.note}</small>{/if}
                  </label>
                {:else}
                  <label class="field" class:span-2={field.full}>
                    <span>{field.label}</span>
                    <input
                      type="text"
                      name={field.key}
                      bind:value={form[field.key]}
                      maxlength={field.maxlength}
                      placeholder={field.placeholder}
                      disabled={saving}
                      autocomplete="off"
                      spellcheck="false"
                    />
                    {#if field.note}<small>{field.note}</small>{/if}
                  </label>
                {/if}
              {/each}
            </div>
            {#if section.id === 'logs' && Object.keys(readOnlySummary).length > 0}
              <details class="readonly-json">
                <summary>Read-only advanced settings</summary>
                <pre>{JSON.stringify(readOnlySummary, null, 2)}</pre>
              </details>
            {/if}
          </section>
        {/each}
      </form>
      <p class="footer-note">Signed in as {me.user.username}. Changes are validated and recorded in the audit log. Passkey settings affect Mallard's sign-in screen immediately.</p>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 980px; margin: 0 auto; padding: 22px 26px 44px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .head-title { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .back-btn { align-self: flex-start; height: 27px; padding: 0 8px; font-size: 11.5px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; line-height: 1.5; }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .save-btn { min-width: 122px; }
  .loading-state { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 64px 0; color: var(--muted); font-size: 13px; }
  .center-state { min-height: 320px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 24px; gap: 7px; }
  .state-icon { width: 48px; height: 48px; display: inline-flex; align-items: center; justify-content: center; border-radius: 12px; border: 1px solid var(--border); background: var(--surface); color: var(--muted); margin-bottom: 6px; }
  .state-icon.error { color: var(--danger); background: var(--danger-soft); border-color: color-mix(in srgb, var(--danger) 35%, transparent); }
  .center-state h2 { margin: 0; font-size: 17px; font-weight: 630; letter-spacing: -0.02em; }
  .center-state p { margin: 0 0 8px; max-width: 440px; color: var(--muted); font-size: 13px; line-height: 1.55; }
  .dirty-banner { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; padding: 8px 10px; border: 1px solid color-mix(in srgb, var(--warn) 35%, transparent); border-radius: 7px; background: var(--warn-soft); color: var(--warn); font-size: 12px; }
  .dirty-banner span { display: inline-flex; align-items: center; gap: 6px; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .form-error { display: flex; align-items: flex-start; gap: 7px; margin-bottom: 10px; padding: 9px 10px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 7px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.45; }
  .form-error :global(svg) { flex: none; margin-top: 1px; }
  .config-form { display: grid; gap: 12px; }
  .form-card { display: grid; gap: 12px; padding: 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); min-width: 0; }
  .card-head h2 { margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  .card-head p { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .info-note, .section-note { margin: 0; padding: 8px 10px; border: 1px solid color-mix(in srgb, var(--info) 28%, transparent); border-radius: 7px; background: var(--info-soft); color: var(--info); font-size: 11.5px; line-height: 1.5; }
  .section-note { border-color: var(--border); background: var(--bg-elevated); color: var(--muted); }
  .fields-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px 12px; }
  .span-2 { grid-column: 1 / -1; }
  .field { display: grid; gap: 5px; min-width: 0; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field > input { width: 100%; min-width: 0; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field > input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field > input:disabled { opacity: 0.6; }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { width: auto; height: auto; margin-top: 2px; accent-color: var(--accent); flex: none; }
  .check-row span { display: grid; gap: 1px; min-width: 0; }
  .check-row strong { font-weight: 570; }
  .check-row strong.warn-text { color: var(--warn); }
  .check-row small { color: var(--faint); font-size: 10.5px; line-height: 1.4; }
  .readonly-json { border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); }
  .readonly-json summary { padding: 8px 10px; cursor: pointer; color: var(--muted); font-size: 11.5px; font-weight: 550; }
  .readonly-json pre { margin: 0; padding: 0 10px 10px; overflow-x: auto; color: var(--text-soft); font-family: var(--font-mono); font-size: 10.5px; line-height: 1.5; }
  .footer-note { margin: 12px 0 0; color: var(--faint); font-size: 11px; line-height: 1.5; }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .head-actions { width: 100%; justify-content: flex-end; }
    .fields-grid { grid-template-columns: 1fr; }
  }
</style>
