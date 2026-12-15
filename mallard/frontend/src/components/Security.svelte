<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    Check,
    Copy,
    ExternalLink,
    Fingerprint,
    KeyRound,
    LoaderCircle,
    LockKeyhole,
    Plus,
    RefreshCw,
    ShieldCheck,
    Smartphone,
    Trash2,
    X
  } from '@lucide/svelte';
  import { api, apiV2, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { ApiKeyRecord, MeData, PasskeyRecord, SecurityData } from '../lib/types';
  import { formatDateTime } from '../lib/format';

  let { me }: { me: MeData } = $props();

  let data = $state<SecurityData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let denied = $state(false);
  let busy = $state<string | null>(null);

  const serverPermLabels = ['Commands', 'Terminal', 'Logs', 'Schedule', 'Backup', 'Files', 'Config', 'Players'];
  const craftyPerms = [
    { name: 'SERVER_CREATION', label: 'Create servers' },
    { name: 'USER_CONFIG', label: 'Manage users' },
    { name: 'ROLES_CONFIG', label: 'Manage roles' }
  ];

  let keyModal = $state(false);
  let keySaving = $state(false);
  let keyError = $state('');
  let keyNameEl = $state<HTMLInputElement | null>(null);
  let keyForm = $state({
    name: '',
    full_access: false,
    server_bits: [true, true, true, true, true, true, true, true],
    crafty_bits: [false, false, false]
  });

  let totpSetup = $state<{ id: string; secret: string; uri: string } | null>(null);
  let totpName = $state('Authenticator app');
  let totpCode = $state('');
  let totpBusy = $state(false);
  let totpError = $state('');

  let secretModal = $state<{ title: string; subtitle: string; value: string; kind: 'token' | 'recovery' } | null>(null);

  let passkeyName = $state('Passkey');
  let passkeyBusy = $state(false);
  let passkeyError = $state('');

  const allowedCrafty = $derived(new Set(data?.allowed_crafty_permissions ?? []));

  function describeError(err: unknown): string {
    return err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Operation failed';
  }

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<SecurityData>('/security');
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

  async function copyText(text: string, label = 'Copied') {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // clipboard can be unavailable without permission; still show feedback
    }
    toast(label, 'success');
  }

  function maskNames(mask: string, labels: string[]): string[] {
    return labels.filter((_, i) => mask[i] === '1');
  }

  function serverSummary(key: ApiKeyRecord): string[] {
    if (key.full_access) return ['All server permissions'];
    return maskNames(key.server_permissions, serverPermLabels);
  }

  function craftySummary(key: ApiKeyRecord): string[] {
    if (key.full_access) return ['All Crafty permissions'];
    return maskNames(
      key.crafty_permissions,
      craftyPerms.map((p) => p.label)
    );
  }

  function toggleServerBit(index: number) {
    keyForm.server_bits = keyForm.server_bits.map((v, i) => (i === index ? !v : v));
  }

  function toggleCraftyBit(index: number) {
    const perm = craftyPerms[index];
    if (!perm || !allowedCrafty.has(perm.name)) return;
    keyForm.crafty_bits = keyForm.crafty_bits.map((v, i) => (i === index ? !v : v));
  }

  async function openKeyModal() {
    keyForm = {
      name: '',
      full_access: false,
      server_bits: [true, true, true, true, true, true, true, true],
      crafty_bits: [false, false, false]
    };
    keyError = '';
    keyModal = true;
    await tick();
    keyNameEl?.focus();
  }

  function closeKeyModal() {
    if (!keySaving) keyModal = false;
  }

  async function createKey(e: SubmitEvent) {
    e.preventDefault();
    if (keySaving || !data) return;
    keyError = '';
    const name = keyForm.name.trim();
    if (name.length < 3 || name.length > 64) {
      keyError = 'API key name must be 3-64 characters.';
      return;
    }
    const uid = data.user.id;
    const fullAccess = Boolean(data.user.superuser && keyForm.full_access);
    const serverMask = fullAccess ? '11111111' : keyForm.server_bits.map((b) => (b ? '1' : '0')).join('');
    const craftyMask = fullAccess
      ? '111'
      : keyForm.crafty_bits
          .map((checked, i) => (checked && allowedCrafty.has(craftyPerms[i].name) ? '1' : '0'))
          .join('');
    keySaving = true;
    try {
      const created = await apiV2<{ id: number | string }>(`/users/${uid}/key/`, {
        method: 'PATCH',
        body: JSON.stringify({
          name,
          server_permissions_mask: serverMask,
          crafty_permissions_mask: craftyMask,
          full_access: fullAccess
        })
      });
      const keyId = created.id;
      let token = '';
      try {
        token = await apiV2<string>(`/users/${uid}/key/${keyId}/`);
      } catch (err) {
        toast(`API key ${name} created, but issuing its token failed: ${describeError(err)}`, 'error');
      }
      keyModal = false;
      await load(true);
      if (token) {
        secretModal = {
          title: `API token for ${name}`,
          subtitle: 'This token is shown now so you can copy it into your automation or monitoring client. Mallard does not store or log it. Treat it like a password.',
          value: typeof token === 'string' ? token : JSON.stringify(token),
          kind: 'token'
        };
      } else {
        toast(`API key ${name} created`, 'success');
      }
    } catch (err) {
      keyError = describeError(err);
    } finally {
      keySaving = false;
    }
  }

  function revealToken(key: ApiKeyRecord) {
    if (!data || busy) return;
    const uid = data.user.id;
    requestConfirm({
      title: `Issue an API token for ${key.name}?`,
      body: 'Crafty generates a bearer token for this key and records the generation in the audit log. Copy it now; it is shown only in this dialog and never stored by Mallard.',
      target: key.name,
      detail: `${key.full_access ? 'Full access' : 'Scoped permissions'} · Key #${key.id}`,
      confirmLabel: 'Generate token',
      onConfirm: async () => {
        busy = `reveal:${key.id}`;
        try {
          const token = await apiV2<string>(`/users/${uid}/key/${key.id}/`);
          secretModal = {
            title: `API token for ${key.name}`,
            subtitle: 'Copy this bearer token now. It grants the permissions shown for this key and is not stored in Mallard.',
            value: typeof token === 'string' ? token : JSON.stringify(token),
            kind: 'token'
          };
        } finally {
          busy = null;
        }
      }
    });
  }

  function deleteKey(key: ApiKeyRecord) {
    if (!data || busy) return;
    const uid = data.user.id;
    requestConfirm({
      title: `Delete API key ${key.name}?`,
      body: 'Any client using a token for this key stops authenticating immediately. This cannot be undone.',
      target: key.name,
      detail: `Key #${key.id} · ${key.full_access ? 'Full access' : 'Scoped permissions'}`,
      confirmLabel: 'Delete key',
      tone: 'danger',
      onConfirm: async () => {
        busy = `key-del:${key.id}`;
        try {
          await apiV2(`/users/${uid}/key/${key.id}/`, { method: 'DELETE' });
          toast(`Deleted API key ${key.name}`, 'success');
          await load(true);
        } finally {
          busy = null;
        }
      }
    });
  }

  async function startTotp() {
    if (!data || busy) return;
    busy = 'totp-start';
    totpError = '';
    try {
      const res = await apiV2<{ otp: { id: string; totp_secret: string; username: string } }>(
        `/users/${data.user.id}/totp/`,
        { method: 'POST' }
      );
      const otp = res.otp;
      const label = encodeURIComponent(`Mallard:${otp.username || data.user.username}`);
      const uri = `otpauth://totp/${label}?secret=${encodeURIComponent(otp.totp_secret)}&issuer=Mallard`;
      totpSetup = { id: otp.id, secret: otp.totp_secret, uri };
      totpName = 'Authenticator app';
      totpCode = '';
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      busy = null;
    }
  }

  function closeTotpSetup() {
    if (totpBusy) return;
    totpSetup = null;
    totpCode = '';
    totpError = '';
  }

  async function verifyTotp(e: SubmitEvent) {
    e.preventDefault();
    if (!totpSetup || !data || totpBusy) return;
    totpError = '';
    const name = totpName.trim();
    const code = totpCode.trim();
    if (name.length < 3) {
      totpError = 'Method name must be at least 3 characters.';
      return;
    }
    if (!/^\d{6}$/.test(code)) {
      totpError = 'Enter the 6-digit code from your authenticator app.';
      return;
    }
    totpBusy = true;
    try {
      const verified = await apiV2<{ backup_codes: string[] }>(
        `/users/${data.user.id}/totp/${totpSetup.id}/verify/`,
        {
          method: 'POST',
          body: JSON.stringify({ name, totp: Number(code) })
        }
      );
      const codes = verified?.backup_codes ?? [];
      totpSetup = null;
      totpCode = '';
      await load(true);
      toast('Authenticator app added', 'success');
      if (codes.length) {
        secretModal = {
          title: 'Recovery codes',
          subtitle: 'Store these single-use backup codes somewhere safe. Each code works once if you lose access to your authenticator app. They are not shown again.',
          value: codes.join('\n'),
          kind: 'recovery'
        };
      }
    } catch (err) {
      totpError = describeError(err);
    } finally {
      totpBusy = false;
    }
  }

  function deleteTotp(method: { id: string; name: string }) {
    if (!data || busy) return;
    const uid = data.user.id;
    requestConfirm({
      title: `Remove ${method.name}?`,
      body: 'This account will no longer accept codes from this authenticator method. If it is your last MFA method, password sign-in may become simpler — or the backend may refuse removal when MFA is required.',
      target: data.user.username,
      detail: `TOTP method ${method.id}`,
      confirmLabel: 'Remove method',
      tone: 'danger',
      onConfirm: async () => {
        busy = `totp-del:${method.id}`;
        try {
          await apiV2(`/users/${uid}/totp/${method.id}/`, { method: 'DELETE' });
          toast(`Removed ${method.name}`, 'success');
          await load(true);
        } finally {
          busy = null;
        }
      }
    });
  }

  function renewRecoveryCodes() {
    if (!data || busy) return;
    const uid = data.user.id;
    requestConfirm({
      title: 'Regenerate recovery codes?',
      body: 'All existing recovery codes stop working immediately and a new set is generated. Store the new codes safely; they are shown only once.',
      target: data.user.username,
      confirmLabel: 'Regenerate codes',
      tone: 'danger',
      onConfirm: async () => {
        busy = 'recovery-renew';
        try {
          const res = await apiV2<{ backup_codes: string[] }>(`/users/${uid}/totp/recovery/renew/`);
          const codes = res?.backup_codes ?? [];
          await load(true);
          if (codes.length) {
            secretModal = {
              title: 'New recovery codes',
              subtitle: 'Previous recovery codes no longer work. Store these single-use codes somewhere safe — they are not shown again.',
              value: codes.join('\n'),
              kind: 'recovery'
            };
          } else {
            toast('Recovery codes regenerated', 'success');
          }
        } finally {
          busy = null;
        }
      }
    });
  }

  function b64urlToBuffer(value: string): ArrayBuffer {
    const base64 = value.replaceAll('-', '+').replaceAll('_', '/');
    const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
    const binary = atob(padded);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.codePointAt(i) ?? 0;
    return bytes.buffer;
  }

  function bufferToB64url(buffer: ArrayBuffer): string {
    const bytes = new Uint8Array(buffer);
    let binary = '';
    for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCodePoint(bytes[i]);
    return btoa(binary).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');
  }

  async function registerPasskey() {
    if (!data || passkeyBusy) return;
    passkeyError = '';
    const name = passkeyName.trim() || 'Passkey';
    passkeyBusy = true;
    try {
      if (!data.passkeys_enabled) {
        passkeyError = 'Passkeys are disabled in this server configuration. Enable them in the preserved Crafty panel configuration first.';
        return;
      }
      if (!window.PublicKeyCredential || !navigator.credentials) {
        passkeyError = 'This browser or page context does not support WebAuthn passkeys (HTTPS is required).';
        return;
      }
      const started = await apiV2<{ challenge_id: string; options: Record<string, unknown> }>(
        `/users/${data.user.id}/passkeys/`,
        { method: 'POST' }
      );
      const options = started.options as Record<string, any>;
      options.challenge = b64urlToBuffer(String(options.challenge));
      if (options.user?.id) options.user.id = b64urlToBuffer(String(options.user.id));
      if (Array.isArray(options.excludeCredentials)) {
        options.excludeCredentials = options.excludeCredentials.map((cred: Record<string, unknown>) => ({
          ...cred,
          id: b64urlToBuffer(String(cred.id))
        }));
      }
      const credential = (await navigator.credentials.create({ publicKey: options as PublicKeyCredentialCreationOptions })) as PublicKeyCredential | null;
      if (!credential) {
        passkeyError = 'Passkey registration was canceled.';
        return;
      }
      const response = credential.response as AuthenticatorAttestationResponse;
      const credentialJson: Record<string, unknown> = {
        id: credential.id,
        rawId: bufferToB64url(credential.rawId),
        type: credential.type,
        response: {
          clientDataJSON: bufferToB64url(response.clientDataJSON),
          attestationObject: bufferToB64url(response.attestationObject)
        }
      };
      if (typeof response.getTransports === 'function') {
        (credentialJson.response as Record<string, unknown>).transports = response.getTransports();
      }
      await apiV2(`/users/${data.user.id}/passkeys/${started.challenge_id}/verify/`, {
        method: 'POST',
        body: JSON.stringify({ name, credential: credentialJson })
      });
      toast(`Registered passkey ${name}`, 'success');
      passkeyName = 'Passkey';
      await load(true);
    } catch (err) {
      const raw = describeError(err);
      if (err instanceof DOMException && (err.name === 'SecurityError' || err.name === 'NotSupportedError')) {
        passkeyError = 'Passkeys require a secure HTTPS page context supported by this browser.';
      } else if (err instanceof DOMException && err.name === 'NotAllowedError') {
        passkeyError = 'Passkey registration was canceled or timed out.';
      } else {
        passkeyError = raw;
      }
    } finally {
      passkeyBusy = false;
    }
  }

  function deletePasskey(pk: PasskeyRecord) {
    if (!data || busy) return;
    const uid = data.user.id;
    requestConfirm({
      title: `Delete passkey ${pk.name}?`,
      body: 'This device can no longer be used to sign in with this passkey. Other sign-in methods remain unchanged.',
      target: data.user.username,
      detail: `${pk.device_type || 'Passkey'} · created ${formatDateTime(pk.created_at)}`,
      confirmLabel: 'Delete passkey',
      tone: 'danger',
      onConfirm: async () => {
        busy = `pk-del:${pk.id}`;
        try {
          await apiV2(`/users/${uid}/passkeys/${pk.id}/`, { method: 'DELETE' });
          toast(`Deleted passkey ${pk.name}`, 'success');
          await load(true);
        } finally {
          busy = null;
        }
      }
    });
  }
</script>

<svelte:head><title>Security · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Security</h1>
          <span class="pill">{me.user.username}</span>
          {#if data}<span class="pill">{data.api_keys.length} API key{data.api_keys.length === 1 ? '' : 's'} · {data.totp.length} MFA method{data.totp.length === 1 ? '' : 's'} · {data.passkeys.length} passkey{data.passkeys.length === 1 ? '' : 's'}</span>{/if}
        </div>
        <p class="head-sub">Self-service API keys, authenticator-app MFA with recovery codes and passkeys for your own account · secrets stay in Crafty's backend and are shown only when generated</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh security settings" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => navigate('/mallard/settings')}>Back to Settings</button>
      </div>
    </header>

    {#if denied}
      <div class="state">
        <LockKeyhole size={22} />
        <h2>Sign-in required</h2>
        <p>Security settings are only available to the signed-in account.</p>
      </div>
    {:else if error && !data}
      <div class="state">
        <AlertTriangle size={22} />
        <h2>Could not load security settings</h2>
        <p>{error}</p>
        <button class="btn" onclick={() => load()}>Try again</button>
      </div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading security settings…</div>
    {:else if data}
      <div class="info-banner">
        <ShieldCheck size={15} />
        <span>These controls act only on your own account. Creating, deleting or issuing credentials is recorded in Crafty's audit log; Mallard never logs token values, TOTP secrets or recovery codes. Values shown in dialogs disappear when you close them.</span>
      </div>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><KeyRound size={15} /> API keys <span class="count-pill">{data.api_keys.length}</span></h2>
            <p class="sub">Bearer tokens for monitoring, Prometheus scraping or automation. Tokens inherit your account authority unless scoped; full access is available only to superusers.</p>
          </div>
          <button class="btn btn-primary" onclick={openKeyModal}><Plus size={13} /> Create API key</button>
        </div>
        {#if data.api_keys.length === 0}
          <div class="empty">
            <KeyRound size={18} />
            <div>
              <strong>No API keys yet</strong>
              <p>Create a scoped key and copy its bearer token once. The OpenMetrics endpoints accept the same token; external clients never see your session cookie.</p>
            </div>
          </div>
        {:else}
          <div class="key-list">
            {#each data.api_keys as key (key.id)}
              <article class="key-row">
                <div class="key-main">
                  <div class="key-title">
                    <strong>{key.name}</strong>
                    <span class="pill">Key #{key.id}</span>
                    {#if key.full_access}<span class="pill pill-warn">Full access</span>{/if}
                  </div>
                  <div class="key-meta">
                    <span>Created {formatDateTime(key.created)}</span>
                    <span class="sep">·</span>
                    <span class="perm-tags">
                      {#each serverSummary(key) as label (label)}<span class="perm-tag">{label}</span>{:else}<span class="perm-tag muted">No server permissions</span>{/each}
                    </span>
                    {#if craftySummary(key).length}
                      <span class="sep">·</span>
                      <span class="perm-tags">
                        {#each craftySummary(key) as label (label)}<span class="perm-tag crafty">{label}</span>{/each}
                      </span>
                    {/if}
                  </div>
                </div>
                <div class="row-actions">
                  <button class="btn small" onclick={() => revealToken(key)} disabled={busy !== null}><KeyRound size={12} /> Issue token</button>
                  <button class="btn small btn-danger" onclick={() => deleteKey(key)} disabled={busy !== null}><Trash2 size={12} /> Delete</button>
                </div>
              </article>
            {/each}
          </div>
        {/if}
      </section>

      <div class="security-grid">
        <section class="section card">
          <div class="section-head">
            <div>
              <h2><Smartphone size={15} /> Authenticator app (TOTP) <span class="count-pill">{data.totp.length}</span></h2>
              <p class="sub">Time-based 6-digit codes. When at least one method is active, password sign-in also requires a code or a single-use recovery code.</p>
            </div>
          </div>
          {#if data.totp.length === 0}
            <div class="empty compact">
              <Smartphone size={17} />
              <div>
                <strong>MFA is not enabled for this account</strong>
                <p>Add an authenticator app to require a 6-digit code at sign-in. Recovery codes are generated once and shown only at setup.</p>
              </div>
            </div>
          {:else}
            <div class="method-list">
              {#each data.totp as method (method.id)}
                <div class="method-row">
                  <div class="method-main">
                    <strong>{method.name}</strong>
                    <small class="mono">TOTP · {method.id.slice(0, 8)}…</small>
                  </div>
                  <button class="btn small btn-danger" onclick={() => deleteTotp(method)} disabled={busy !== null}><Trash2 size={12} /> Remove</button>
                </div>
              {/each}
            </div>
          {/if}
          <div class="card-actions">
            <button class="btn btn-primary" onclick={startTotp} disabled={busy !== null}>
              {#if busy === 'totp-start'}<LoaderCircle size={13} class="spin" /> Starting…{:else}<Plus size={13} /> Add authenticator app{/if}
            </button>
            <button class="btn" onclick={renewRecoveryCodes} disabled={busy !== null || data.totp.length === 0} title={data.totp.length === 0 ? 'Add an authenticator app first' : 'Generate a new set of recovery codes'}>
              <RefreshCw size={13} /> Regenerate recovery codes
            </button>
          </div>
          <p class="hint"><ShieldCheck size={12} /> Recovery codes remaining: <strong class="tabular">{data.recovery_code_count}</strong>. Each code signs in once in place of an authenticator code. Backup codes are never displayed again after the dialog closes; renew them if lost.</p>
        </section>

        <section class="section card">
          <div class="section-head">
            <div>
              <h2><Fingerprint size={15} /> Passkeys <span class="count-pill">{data.passkeys.length}</span></h2>
              <p class="sub">WebAuthn credentials on this account. They can be used from the preserved Crafty sign-in page when passkey auth is enabled on the panel.</p>
            </div>
            {#if !data.passkeys_enabled}<span class="pill pill-warn">Disabled on server</span>{:else}<span class="pill pill-ok"><Check size={11} /> Enabled</span>{/if}
          </div>
          {#if !data.passkeys_enabled}
            <div class="notice-row">
              <LockKeyhole size={14} />
              <p>Passkey sign-in/registration is disabled in this Crafty configuration. Existing passkeys remain listed below and can be removed. Enable passkey auth in the <button class="inline-link" onclick={() => window.location.assign('/panel/panel_config')}>preserved panel configuration</button> to register new passkeys; the Mallard login page does not yet offer a passkey button (use <a href="/login">legacy sign-in</a> for passkey login).</p>
            </div>
          {:else}
            <div class="passkey-form">
              <label class="field">
                <span>New passkey name</span>
                <input type="text" maxlength="64" bind:value={passkeyName} disabled={passkeyBusy} placeholder="Laptop fingerprint" />
              </label>
              <button class="btn btn-primary" onclick={registerPasskey} disabled={passkeyBusy}>
                {#if passkeyBusy}<LoaderCircle size={13} class="spin" /> Waiting for authenticator…{:else}<Fingerprint size={13} /> Register passkey{/if}
              </button>
            </div>
          {/if}
          {#if passkeyError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{passkeyError}</span></div>{/if}
          {#if data.passkeys.length === 0}
            <div class="empty compact">
              <Fingerprint size={17} />
              <div>
                <strong>No passkeys registered</strong>
                <p>A passkey lets you sign in with this device's screen lock, Windows Hello or a security key.</p>
              </div>
            </div>
          {:else}
            <div class="method-list">
              {#each data.passkeys as pk (pk.id)}
                <div class="method-row">
                  <div class="method-main">
                    <strong>{pk.name}{#if pk.backed_up}<span class="pill pill-ok tiny">Synced</span>{/if}</strong>
                    <small>{pk.device_type || 'Passkey'} · created {formatDateTime(pk.created_at)} · last used {pk.last_used_at ? formatDateTime(pk.last_used_at) : 'never'}</small>
                  </div>
                  <button class="btn small btn-danger" onclick={() => deletePasskey(pk)} disabled={busy !== null}><Trash2 size={12} /> Delete</button>
                </div>
              {/each}
            </div>
          {/if}
          <p class="hint"><ExternalLink size={12} /> Passkey login is performed on the preserved <a href="/login">Crafty sign-in page</a>; Mallard's own login supports password + TOTP/backup codes.</p>
        </section>
      </div>

      <p class="footer-note">All credential operations call Crafty's per-user endpoints with this session. Mallard does not store API tokens, TOTP secrets, recovery codes or passkey private material; generated values are held in browser state only until the dialog closes.</p>
    {/if}
  </div>
</div>

{#if keyModal && data}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closeKeyModal(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="key-modal-title">
      <div class="modal-head">
        <div><h2 id="key-modal-title">Create API key</h2><p>{data.user.username} · scoped bearer token for external clients</p></div>
        <button class="icon-btn" onclick={closeKeyModal} disabled={keySaving} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body scroll-thin" onsubmit={createKey}>
        <label class="field">
          <span>Key name</span>
          <input bind:this={keyNameEl} type="text" maxlength="64" bind:value={keyForm.name} placeholder="Prometheus scraper" disabled={keySaving} autocomplete="off" spellcheck="false" />
          <small>At least 3 characters. Names must be unique in Crafty.</small>
        </label>
        {#if data.user.superuser}
          <label class="check-row">
            <input type="checkbox" bind:checked={keyForm.full_access} disabled={keySaving} />
            <span><strong>Full access (superuser authority)</strong><small>Grants every server and Crafty permission, like your superuser session. Use only for trusted local automation.</small></span>
          </label>
        {/if}
        <div class="field" class:dim={keyForm.full_access}>
          <span>Server permissions</span>
          <div class="bit-grid">
            {#each serverPermLabels as label, i (label)}
              <label class="bit-check">
                <input type="checkbox" checked={keyForm.server_bits[i]} onchange={() => toggleServerBit(i)} disabled={keySaving || keyForm.full_access} />
                <span>{label}</span>
              </label>
            {/each}
          </div>
          <small>Key masks intersect with your account's per-server role permissions; a key can never grant a server you cannot access.</small>
        </div>
        <div class="field" class:dim={keyForm.full_access}>
          <span>Crafty administration permissions</span>
          <div class="bit-grid crafty">
            {#each craftyPerms as perm, i (perm.name)}
              <label class="bit-check" class:disabled={!allowedCrafty.has(perm.name)}>
                <input type="checkbox" checked={keyForm.crafty_bits[i]} onchange={() => toggleCraftyBit(i)} disabled={keySaving || keyForm.full_access || !allowedCrafty.has(perm.name)} />
                <span>{perm.label}</span>
              </label>
            {/each}
          </div>
          <small>Disabled options are permissions your account does not currently hold. Crafty combines account and key masks for authorization.</small>
        </div>
        {#if keyError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{keyError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeKeyModal} disabled={keySaving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={keySaving}>
            {#if keySaving}<LoaderCircle size={13} class="spin" /> Creating…{:else}<KeyRound size={13} /> Create key &amp; issue token{/if}
          </button>
        </div>
      </form>
    </div>
  </div>
{/if}

{#if totpSetup && data}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closeTotpSetup(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="totp-modal-title">
      <div class="modal-head">
        <div><h2 id="totp-modal-title">Add authenticator app</h2><p>{data.user.username} · verify one code to finish enrollment</p></div>
        <button class="icon-btn" onclick={closeTotpSetup} disabled={totpBusy} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body scroll-thin" onsubmit={verifyTotp}>
        <div class="setup-step">
          <span class="step-num">1</span>
          <div>
            <strong>Add this secret to your authenticator app</strong>
            <p>In Google Authenticator, 1Password, Authy, Microsoft Authenticator or a compatible app, add an account using the setup key or the otpauth link.</p>
            <div class="secret-box">
              <span class="secret-label">Setup key</span>
              <code class="secret-value">{totpSetup.secret}</code>
              <button type="button" class="mini-btn" onclick={() => copyText(totpSetup?.secret ?? '', 'Setup key copied')} aria-label="Copy setup key" title="Copy"><Copy size={13} /></button>
            </div>
            <div class="secret-box">
              <span class="secret-label">otpauth link</span>
              <code class="secret-value uri">{totpSetup.uri}</code>
              <button type="button" class="mini-btn" onclick={() => copyText(totpSetup?.uri ?? '', 'otpauth link copied')} aria-label="Copy otpauth link" title="Copy"><Copy size={13} /></button>
            </div>
            <small class="setup-note">Issuer <strong>Mallard</strong> · account <strong>{data.user.username}</strong>. The secret is held by this browser only until you cancel or finish.</small>
          </div>
        </div>
        <div class="setup-step">
          <span class="step-num">2</span>
          <div class="verify-fields">
            <strong>Name this method and enter its current 6-digit code</strong>
            <label class="field">
              <span>Method name</span>
              <input type="text" maxlength="64" bind:value={totpName} disabled={totpBusy} placeholder="Phone authenticator" />
            </label>
            <label class="field">
              <span>Authenticator code</span>
              <input type="text" class="mono code-input" inputmode="numeric" maxlength="6" bind:value={totpCode} disabled={totpBusy} placeholder="000000" autocomplete="one-time-code" />
            </label>
          </div>
        </div>
        {#if totpError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{totpError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeTotpSetup} disabled={totpBusy}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={totpBusy}>
            {#if totpBusy}<LoaderCircle size={13} class="spin" /> Verifying…{:else}<Check size={13} /> Verify &amp; enable MFA{/if}
          </button>
        </div>
      </form>
    </div>
  </div>
{/if}

{#if secretModal}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) secretModal = null; }}>
    <div class="modal animate-pop secret-modal" role="dialog" aria-modal="true" aria-labelledby="secret-modal-title">
      <div class="modal-head">
        <div><h2 id="secret-modal-title">{secretModal.title}</h2><p>{secretModal.kind === 'token' ? 'Bearer token · shown for this dialog only' : 'Single-use recovery codes · shown once'}</p></div>
        <button class="icon-btn" onclick={() => (secretModal = null)} aria-label="Close"><X size={16} /></button>
      </div>
      <div class="modal-body">
        <p class="secret-warning"><AlertTriangle size={14} /> {secretModal.subtitle}</p>
        <textarea class="secret-output mono" readonly rows={secretModal.kind === 'recovery' ? 7 : 4} value={secretModal.value} aria-label="Secret value"></textarea>
        <div class="modal-actions">
          <button class="btn" onclick={() => secretModal && copyText(secretModal.value, 'Copied to clipboard')}><Copy size={13} /> Copy {secretModal.kind === 'token' ? 'token' : 'codes'}</button>
          <button class="btn btn-primary" onclick={() => (secretModal = null)}>I have copied it — close</button>
        </div>
      </div>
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
  .info-banner { display: flex; align-items: flex-start; gap: 8px; padding: 9px 11px; margin-bottom: 14px; border: 1px solid color-mix(in srgb, var(--info) 28%, transparent); border-radius: 8px; background: var(--info-soft); color: var(--info); font-size: 11.5px; line-height: 1.5; }
  .info-banner :global(svg) { flex: none; margin-top: 1px; }
  .section { padding-bottom: 18px; margin-bottom: 18px; border-bottom: 1px solid var(--border); }
  .section:last-of-type { border-bottom: none; }
  .section.card { padding: 12px 13px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); margin-bottom: 0; }
  .security-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 14px; }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13.5px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .count-pill { padding: 1px 6px; border-radius: 999px; background: var(--surface-active); color: var(--muted); font-size: 10.5px; font-weight: 600; }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .key-list, .method-list { display: grid; gap: 7px; }
  .key-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 10px 11px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
  .key-main { min-width: 0; display: grid; gap: 5px; }
  .key-title { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
  .key-title strong { font-size: 12.5px; font-weight: 610; margin-right: 2px; }
  .key-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; color: var(--muted); font-size: 11px; line-height: 1.45; }
  .sep { color: var(--faint); }
  .perm-tags { display: inline-flex; flex-wrap: wrap; gap: 4px; }
  .perm-tag { padding: 1px 5px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg-elevated); color: var(--text-soft); font-size: 10px; }
  .perm-tag.crafty { border-color: var(--accent-border); color: var(--accent-bright); background: var(--accent-soft); }
  .perm-tag.muted { color: var(--faint); }
  .row-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 5px; flex: none; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .empty { display: flex; align-items: flex-start; gap: 9px; padding: 13px 12px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); font-size: 12px; line-height: 1.5; }
  .empty.compact { padding: 10px 11px; margin-top: 8px; }
  .empty :global(svg) { flex: none; color: var(--faint); margin-top: 1px; }
  .empty strong { color: var(--text-soft); font-size: 12px; }
  .empty p { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; }
  .method-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); }
  .method-main { display: grid; gap: 2px; min-width: 0; }
  .method-main strong { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 590; color: var(--text-soft); }
  .method-main small { color: var(--faint); font-size: 10.5px; overflow-wrap: anywhere; }
  .pill.tiny { padding: 0 4px; font-size: 9px; }
  .card-actions { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 11px; padding-top: 10px; border-top: 1px solid var(--border); }
  .hint { display: flex; align-items: flex-start; gap: 5px; margin: 10px 0 0; color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .hint :global(svg) { flex: none; margin-top: 1px; }
  .hint a, .notice-row a { color: var(--accent-bright); text-decoration: underline; text-underline-offset: 2px; }
  .notice-row { display: flex; align-items: flex-start; gap: 7px; padding: 8px 9px; margin-bottom: 8px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); color: var(--muted); font-size: 11.5px; line-height: 1.5; }
  .notice-row :global(svg) { flex: none; margin-top: 1px; }
  .notice-row p { margin: 0; }
  .passkey-form { display: grid; grid-template-columns: 1fr auto; align-items: end; gap: 8px; margin-bottom: 8px; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field input, .field select { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input:focus, .field select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field input:disabled { opacity: 0.6; }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .field.dim { opacity: 0.6; }
  .bit-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
  .bit-grid.crafty { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .bit-check { display: flex; align-items: center; gap: 5px; padding: 5px 6px; border: 1px solid var(--border); border-radius: 5px; background: var(--bg-elevated); font-size: 11px; font-weight: 480; color: var(--muted); }
  .bit-check input { width: auto; height: auto; accent-color: var(--accent); }
  .bit-check.disabled { opacity: 0.5; }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { margin-top: 2px; accent-color: var(--accent); }
  .check-row span { display: grid; gap: 1px; }
  .check-row strong { font-weight: 570; }
  .check-row small { color: var(--faint); font-size: 10.5px; line-height: 1.4; }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; margin-top: 8px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .inline-link { border: none; background: none; padding: 0; color: var(--accent-bright); font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
  .footer-note { margin: 10px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  .state { margin: 44px auto; max-width: 440px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  .modal-overlay { position: fixed; inset: 0; z-index: 110; display: flex; align-items: flex-start; justify-content: center; padding: 6vh 16px 16px; background: rgba(2, 6, 5, 0.6); backdrop-filter: blur(4px); overflow-y: auto; }
  .modal { width: min(560px, 100%); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 11px; box-shadow: var(--shadow); overflow: hidden; }
  .modal.secret-modal { width: min(620px, 100%); }
  .modal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--border); }
  .modal-head h2 { margin: 0; font-size: 15px; font-weight: 630; }
  .modal-head p { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; }
  .modal-body { padding: 14px 16px 16px; display: grid; gap: 12px; max-height: calc(90vh - 70px); overflow-y: auto; }
  .modal-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 8px; padding-top: 4px; }
  .setup-step { display: flex; align-items: flex-start; gap: 9px; }
  .step-num { width: 20px; height: 20px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; background: var(--accent-soft); border: 1px solid var(--accent-border); color: var(--accent-bright); font-size: 10.5px; font-weight: 650; }
  .setup-step > div { display: grid; gap: 6px; flex: 1; min-width: 0; }
  .setup-step strong { font-size: 12.5px; font-weight: 600; color: var(--text); }
  .setup-step p { margin: 0; color: var(--muted); font-size: 11.5px; line-height: 1.5; }
  .secret-box { display: flex; align-items: center; gap: 6px; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); }
  .secret-label { flex: none; width: 72px; color: var(--faint); font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; }
  .secret-value { flex: 1; min-width: 0; color: var(--text-soft); font-size: 11.5px; overflow-wrap: anywhere; }
  .secret-value.uri { font-size: 10px; color: var(--muted); }
  .mini-btn { width: 24px; height: 24px; flex: none; display: inline-flex; align-items: center; justify-content: center; border: none; border-radius: 4px; background: transparent; color: var(--muted); }
  .mini-btn:hover { background: var(--surface-hover); color: var(--text); }
  .setup-note { color: var(--faint); font-size: 10.5px; line-height: 1.45; }
  .verify-fields { display: grid; gap: 8px; grid-template-columns: 1fr 0.8fr; align-items: end; }
  .verify-fields strong { grid-column: 1 / -1; }
  .code-input { letter-spacing: 0.16em; font-size: 14px !important; }
  .secret-warning { display: flex; align-items: flex-start; gap: 6px; margin: 0; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--warning) 32%, transparent); border-radius: 6px; background: color-mix(in srgb, var(--warning) 10%, transparent); color: var(--text-soft); font-size: 11.5px; line-height: 1.5; }
  .secret-warning :global(svg) { flex: none; margin-top: 1px; color: var(--warning); }
  .secret-output { width: 100%; resize: vertical; padding: 9px 10px; border: 1px solid var(--border-strong); border-radius: 7px; background: var(--bg-elevated); color: var(--text); font-size: 11.5px; line-height: 1.55; outline: none; overflow-wrap: anywhere; }
  @media (max-width: 860px) {
    .security-grid { grid-template-columns: 1fr; }
  }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head, .section-head { flex-direction: column; gap: 10px; }
    .key-row { flex-direction: column; }
    .row-actions { width: 100%; justify-content: flex-start; }
    .passkey-form, .verify-fields { grid-template-columns: 1fr; }
    .bit-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .modal-overlay { padding: 10px; }
  }
</style>
