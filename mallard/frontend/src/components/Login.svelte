<script lang="ts">
  import { Eye, EyeOff, Fingerprint, LoaderCircle, LockKeyhole, Moon, Sun, TerminalSquare, Activity, ShieldCheck } from '@lucide/svelte';
  import DuckLogo from './DuckLogo.svelte';
  import { login, api, apiV2, ApiError } from '../lib/api';
  import { themeState, toggleTheme } from '../lib/theme.svelte';
  import { navigate } from '../lib/router.svelte';
  import type { MeData } from '../lib/types';
  import {
    describePasskeyError,
    passkeysSupported,
    prepareRequestOptions,
    serializeAssertionCredential
  } from '../lib/webauthn';

  let { onAuthenticated, nextPath }: { onAuthenticated: (me: MeData) => void; nextPath?: string } = $props();

  let username = $state('admin');
  let password = $state('');
  let totp = $state('');
  let mfaMode = $state<'totp' | 'backup_code'>('totp');
  let showPassword = $state(false);
  let needsTotp = $state(false);
  let loading = $state(false);
  let passkeyLoading = $state(false);
  let error = $state('');
  const busy = $derived(loading || passkeyLoading);

  function finishSignIn(me: MeData) {
    onAuthenticated(me);
    if (nextPath && nextPath !== '/mallard/login') navigate(nextPath, { replace: true });
    else navigate('/mallard/', { replace: true });
  }

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (busy) return;
    error = '';
    if (!username.trim() || !password) {
      error = 'Enter your username and password.';
      return;
    }
    const code = totp.trim();
    if (needsTotp && !code) {
      error = 'Enter your authenticator code or backup code.';
      return;
    }
    loading = true;
    try {
      await login(
        username.trim(),
        password,
        needsTotp && mfaMode === 'totp' ? code : undefined,
        needsTotp && mfaMode === 'backup_code' ? code : undefined
      );
      const me = await api<MeData>('/me');
      finishSignIn(me);
    } catch (err) {
      if (err instanceof ApiError) {
        error = err.message;
        if (!code || /totp|2fa|authenticator/i.test(err.message) || err.code === '2FA' || err.code === 'TOTP_REQUIRED') {
          needsTotp = true;
        }
      } else {
        error = 'Sign-in failed. Try again.';
      }
    } finally {
      loading = false;
    }
  }

  async function signInWithPasskey() {
    if (busy) return;
    error = '';
    if (!passkeysSupported()) {
      error = 'This browser or page context does not support WebAuthn passkeys (HTTPS is required).';
      return;
    }
    passkeyLoading = true;
    try {
      const trimmed = username.trim();
      const body = /^[a-zA-Z0-9_-]{3,20}$/.test(trimmed) ? { username: trimmed } : {};
      const started = await apiV2<{ challenge_id: string; options: Record<string, unknown> }>(
        '/auth/passkey/login/options/',
        { method: 'POST', body: JSON.stringify(body) }
      );
      const publicKey = prepareRequestOptions(started.options ?? {});
      const credential = (await navigator.credentials.get({ publicKey })) as PublicKeyCredential | null;
      if (!credential) {
        error = 'Passkey sign-in was canceled.';
        return;
      }
      const credentialJson = serializeAssertionCredential(credential);
      await apiV2('/auth/passkey/login/verify/', {
        method: 'POST',
        body: JSON.stringify({ challenge_id: started.challenge_id, credential: credentialJson })
      });
      const me = await api<MeData>('/me');
      finishSignIn(me);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'PASSKEY_DISABLED') {
        error = 'Passkey sign-in is disabled on this server. Ask an administrator to enable it in Settings → Panel configuration.';
      } else {
        error = describePasskeyError(err, 'sign-in');
      }
    } finally {
      passkeyLoading = false;
    }
  }
</script>

<svelte:head><title>Sign in · Mallard</title></svelte:head>

<div class="login-shell">
  <button class="icon-btn login-theme" onclick={toggleTheme} aria-label="Toggle color theme" title="Toggle theme">
    {#if themeState.theme === 'dark'}<Sun size={16} />{:else}<Moon size={16} />{/if}
  </button>

  <section class="login-brand" aria-label="Mallard">
    <div class="brand-grid" aria-hidden="true"></div>
    <div class="brand-content">
      <div class="brand-top">
        <span class="brand-mark"><DuckLogo size={34} /></span>
        <span class="brand-word">Mallard</span>
      </div>
      <div class="brand-copy">
        <p class="eyebrow">Self-hosted Minecraft operations</p>
        <h1>Your server,<br />clearly in view.</h1>
        <p class="brand-sub">
          Check reachability, read the live console and run commands from one address. One sign-in for every server you operate.
        </p>
      </div>
      <ul class="brand-points">
        <li><Activity size={15} /><span>Live server health and recent telemetry</span></li>
        <li><TerminalSquare size={15} /><span>Streaming console with contextual local completion</span></li>
        <li><ShieldCheck size={15} /><span>Per-server roles enforced by the backend</span></li>
      </ul>
      <p class="brand-foot">Derived from Crafty Controller 4 · GPLv3</p>
    </div>
  </section>

  <section class="login-form-wrap">
    <div class="login-form-inner">
      <div class="mobile-brand">
        <span class="brand-mark" style="color: var(--accent)"><DuckLogo size={30} /></span>
        <span class="brand-word">Mallard</span>
      </div>
      <h2>Sign in</h2>
      <p class="form-lede">Use your Mallard account.</p>

      <form onsubmit={submit} class="login-form" novalidate>
        <label class="field">
          <span>Username</span>
          <input
            type="text"
            name="username"
            autocomplete="username"
            bind:value={username}
            disabled={busy}
            spellcheck="false"
            autocapitalize="none"
          />
        </label>
        <label class="field">
          <span>Password</span>
          <div class="password-wrap">
            <input
              type={showPassword ? 'text' : 'password'}
              name="password"
              autocomplete="current-password"
              bind:value={password}
              disabled={busy}
              placeholder="Enter your password"
            />
            <button
              type="button"
              class="icon-btn password-toggle"
              onclick={() => (showPassword = !showPassword)}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              tabindex="-1"
            >
              {#if showPassword}<EyeOff size={15} />{:else}<Eye size={15} />{/if}
            </button>
          </div>
        </label>
        {#if needsTotp}
          <div class="mfa-row">
            <label class="field">
              <span>MFA method</span>
              <select bind:value={mfaMode} disabled={busy}>
                <option value="totp">Authenticator app (6-digit code)</option>
                <option value="backup_code">Backup recovery code</option>
              </select>
            </label>
            <label class="field">
              <span>{mfaMode === 'totp' ? 'Authenticator code' : 'Backup code'}</span>
              <input
                type="text"
                name="totp"
                inputmode={mfaMode === 'totp' ? 'numeric' : 'text'}
                autocomplete="one-time-code"
                maxlength={mfaMode === 'totp' ? 6 : 24}
                bind:value={totp}
                disabled={busy}
                placeholder={mfaMode === 'totp' ? '6-digit code' : 'ABCD-EFGH-IJKL-MNOP'}
                spellcheck="false"
                autocapitalize="characters"
              />
            </label>
          </div>
        {:else}
          <button type="button" class="mfa-toggle" onclick={() => { needsTotp = true; totp = ''; }} disabled={busy}>
            Signing in with an authenticator or backup code?
          </button>
        {/if}

        {#if error}
          <div class="login-error" role="alert">
            <LockKeyhole size={14} />
            <span>{error}</span>
          </div>
        {/if}

        <button type="submit" class="login-submit" disabled={busy}>
          {#if loading}<LoaderCircle size={15} class="spin" /> Signing in…{:else}Sign in{/if}
        </button>
      </form>

      <div class="login-alt">
        <div class="login-divider"><span>or continue with</span></div>
        <button type="button" class="passkey-submit" onclick={signInWithPasskey} disabled={busy}>
          {#if passkeyLoading}<LoaderCircle size={15} class="spin" /> Waiting for passkey…{:else}<Fingerprint size={15} /> Sign in with a passkey{/if}
        </button>
      </div>

      <div class="login-meta">
        <span>Session cookie is issued by the local backend.</span>
      </div>
    </div>
  </section>
</div>

<style>
  .mfa-toggle { justify-self: start; border: none; background: none; padding: 0; color: var(--accent-bright); font-size: 11.5px; font-weight: 550; cursor: pointer; text-align: left; }
  .mfa-toggle:hover { text-decoration: underline; text-underline-offset: 2px; }
  .mfa-row { display: grid; grid-template-columns: 0.9fr 1.1fr; gap: 8px; }
  .mfa-row select { width: 100%; height: 36px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 7px; color: var(--text); padding: 0 8px; font-size: 12px; outline: none; }
  .mfa-row select:focus { border-color: var(--accent); }
  @media (max-width: 460px) { .mfa-row { grid-template-columns: 1fr; } }
  .login-shell {
    height: 100%;
    display: grid;
    grid-template-columns: minmax(0, 1.08fr) minmax(380px, 0.92fr);
    background: var(--bg);
    overflow-y: auto;
  }
  .login-theme {
    position: fixed;
    top: 14px;
    right: 14px;
    z-index: 5;
    background: var(--surface);
    border-color: var(--border);
  }
  .login-brand {
    position: relative;
    display: flex;
    align-items: stretch;
    background: radial-gradient(120% 80% at 20% 0%, rgba(16, 185, 129, 0.13), transparent 55%), var(--bg-elevated);
    border-right: 1px solid var(--border);
    overflow: hidden;
  }
  .brand-grid {
    position: absolute;
    inset: 0;
    background-image: linear-gradient(var(--border) 1px, transparent 1px), linear-gradient(90deg, var(--border) 1px, transparent 1px);
    background-size: 44px 44px;
    opacity: 0.28;
    mask-image: radial-gradient(80% 70% at 30% 30%, black, transparent 78%);
  }
  .brand-content {
    position: relative;
    display: flex;
    flex-direction: column;
    width: 100%;
    padding: 42px 48px 34px;
  }
  .brand-top,
  .mobile-brand {
    display: flex;
    align-items: center;
    gap: 11px;
  }
  .brand-mark {
    display: inline-flex;
    color: var(--accent);
  }
  .brand-word {
    font-size: 18px;
    font-weight: 650;
    letter-spacing: -0.02em;
  }
  .brand-copy {
    margin: auto 0;
    max-width: 460px;
  }
  .eyebrow {
    margin: 0 0 14px;
    color: var(--accent-bright);
    font-size: 11px;
    font-weight: 650;
    letter-spacing: 0.12em;
    text-transform: uppercase;
  }
  .brand-copy h1 {
    margin: 0;
    font-size: clamp(34px, 4.2vw, 52px);
    line-height: 1.03;
    letter-spacing: -0.045em;
    font-weight: 640;
  }
  .brand-sub {
    margin: 20px 0 0;
    max-width: 400px;
    color: var(--muted);
    font-size: 14px;
    line-height: 1.6;
  }
  .brand-points {
    list-style: none;
    margin: 0 0 26px;
    padding: 0;
    display: grid;
    gap: 10px;
    color: var(--text-soft);
    font-size: 12.5px;
  }
  .brand-points li {
    display: flex;
    align-items: center;
    gap: 9px;
  }
  .brand-points :global(svg) {
    color: var(--accent);
    flex: none;
  }
  .brand-foot {
    margin: 0;
    color: var(--faint);
    font-size: 11.5px;
  }
  .login-form-wrap {
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 32px;
  }
  .login-form-inner {
    width: 100%;
    max-width: 352px;
  }
  .mobile-brand {
    display: none;
    margin-bottom: 30px;
  }
  h2 {
    margin: 0;
    font-size: 23px;
    font-weight: 620;
    letter-spacing: -0.025em;
  }
  .form-lede {
    margin: 6px 0 26px;
    color: var(--muted);
    font-size: 13px;
  }
  .login-form {
    display: grid;
    gap: 15px;
  }
  .field {
    display: grid;
    gap: 6px;
    font-size: 12px;
    font-weight: 560;
    color: var(--text-soft);
  }
  .field input {
    height: 38px;
    font-size: 13.5px;
    width: 100%;
  }
  .password-wrap {
    position: relative;
  }
  .password-wrap input {
    padding-right: 38px;
  }
  .password-toggle {
    position: absolute;
    right: 3px;
    top: 4px;
  }
  .login-error {
    display: flex;
    align-items: flex-start;
    gap: 7px;
    padding: 9px 10px;
    border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent);
    background: var(--danger-soft);
    color: var(--danger);
    border-radius: 6px;
    font-size: 12px;
    line-height: 1.4;
  }
  .login-error :global(svg) {
    margin-top: 1px;
    flex: none;
  }
  .login-submit {
    height: 38px;
    margin-top: 4px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    background: var(--accent);
    color: var(--accent-contrast);
    border: none;
    border-radius: 7px;
    font-size: 13px;
    font-weight: 620;
    transition: background 120ms ease;
  }
  .login-submit:hover:not(:disabled) {
    background: var(--accent-bright);
  }
  .login-submit:disabled {
    opacity: 0.65;
  }
  .login-alt {
    margin-top: 16px;
    display: grid;
    gap: 12px;
  }
  .login-divider {
    display: flex;
    align-items: center;
    gap: 10px;
    color: var(--faint);
    font-size: 11px;
  }
  .login-divider::before,
  .login-divider::after {
    content: '';
    flex: 1;
    height: 1px;
    background: var(--border);
  }
  .passkey-submit {
    height: 38px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    border: 1px solid var(--border-strong);
    border-radius: 7px;
    background: var(--surface);
    color: var(--text-soft);
    font-size: 13px;
    font-weight: 580;
    transition: background 120ms ease, border-color 120ms ease, color 120ms ease;
  }
  .passkey-submit:hover:not(:disabled) {
    background: var(--surface-hover);
    border-color: var(--accent-border);
    color: var(--text);
  }
  .passkey-submit:disabled {
    opacity: 0.65;
  }
  .login-meta {
    margin-top: 24px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
    display: grid;
    gap: 7px;
    color: var(--faint);
    font-size: 11.5px;
  }
  .spin {
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
  @media (max-width: 860px) {
    .login-shell {
      grid-template-columns: 1fr;
      height: 100%;
    }
    .login-brand {
      display: none;
    }
    .login-form-wrap {
      align-items: flex-start;
      padding: 72px 22px 32px;
    }
    .mobile-brand {
      display: flex;
    }
  }
</style>
