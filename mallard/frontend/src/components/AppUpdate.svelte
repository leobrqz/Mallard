<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import {
    AlertTriangle,
    CheckCircle2,
    Download,
    ExternalLink,
    Info,
    LoaderCircle,
    RefreshCw,
    RotateCw,
    ShieldCheck
  } from '@lucide/svelte';
  import { checkAppUpdate, getAppUpdateStatus, installAppUpdate } from '../lib/appUpdate';
  import { ApiError } from '../lib/api';
  import { toast } from '../lib/ui.svelte';
  import type { UpdateStatus } from '../lib/types';

  let status = $state<UpdateStatus | null>(null);
  let loading = $state(true);
  let action = $state<'check' | 'install' | null>(null);
  let actionError = $state('');
  let initialVersion = $state<string | null>(null);
  let mounted = false;
  let timer: number | null = null;
  let pollStarted = 0;

  function errorMessage(err: unknown, fallback: string): string {
    if (err instanceof ApiError) return err.message || fallback;
    if (err instanceof Error) return err.message || fallback;
    return fallback;
  }

  function isBusy(value: UpdateStatus | null): boolean {
    return Boolean(
      value &&
        (value.checking ||
          value.installing ||
          value.status === 'checking' ||
          value.status === 'downloading' ||
          value.status === 'verifying' ||
          value.status === 'restarting')
    );
  }

  function clearTimer() {
    if (timer !== null) {
      window.clearTimeout(timer);
      timer = null;
    }
  }

  function poll() {
    if (timer !== null || !mounted) return;
    if (!pollStarted) pollStarted = Date.now();
    const tick = async () => {
      timer = null;
      if (!mounted) return;
      let next: UpdateStatus;
      try {
        next = await getAppUpdateStatus();
      } catch (err) {
        const current = status;
        const stillWaiting = Boolean(current && isBusy(current));
        if (stillWaiting && Date.now() - pollStarted < 120000) {
          timer = window.setTimeout(tick, 1000);
          return;
        }
        if (stillWaiting && status) {
          const message = 'Mallard did not come back yet. Reload the page when it is available.';
          status = { ...status, installing: false, checking: false, status: 'error', error: message, message };
        }
        return;
      }
      if (!mounted) return;
      if (initialVersion && next.current_version !== initialVersion) {
        window.location.reload();
        return;
      }
      status = next;
      if (isBusy(next)) {
        timer = window.setTimeout(tick, next.status === 'checking' ? 700 : 1000);
      } else {
        pollStarted = 0;
      }
    };
    timer = window.setTimeout(tick, 600);
  }

  function startPollingIfBusy(value: UpdateStatus | null) {
    if (isBusy(value)) poll();
  }

  async function loadInitial() {
    try {
      const next = await getAppUpdateStatus();
      if (!mounted) return;
      status = next;
      if (!initialVersion) initialVersion = next.current_version;
      startPollingIfBusy(next);
    } catch (err) {
      if (mounted) actionError = errorMessage(err, 'Could not read update status.');
    } finally {
      if (mounted) loading = false;
    }
  }

  async function handleCheck() {
    if (action !== null || isBusy(status)) return;
    action = 'check';
    actionError = '';
    try {
      const next = await checkAppUpdate();
      status = next;
      if (!initialVersion) initialVersion = next.current_version;
      if (next.status === 'available' && next.latest_version) {
        toast(`Mallard v${next.latest_version} is available`, 'success');
      } else if (next.status === 'up_to_date') {
        toast('You are already on the latest stable version', 'success');
      }
      if (next.status === 'error' && next.error) toast(next.error, 'error');
      startPollingIfBusy(next);
    } catch (err) {
      actionError = errorMessage(err, 'Could not check for updates.');
    } finally {
      action = null;
    }
  }

  async function handleInstall() {
    if (action !== null || isBusy(status)) return;
    action = 'install';
    actionError = '';
    try {
      const next = await installAppUpdate();
      status = next;
      if (!initialVersion) initialVersion = next.current_version;
      pollStarted = Date.now();
      startPollingIfBusy(next);
    } catch (err) {
      actionError = errorMessage(err, 'Could not start the update.');
    } finally {
      action = null;
    }
  }

  onMount(() => {
    mounted = true;
    void loadInitial();
  });

  onDestroy(() => {
    mounted = false;
    clearTimer();
  });

  function busyNow(): boolean {
    return loading || action !== null || isBusy(status);
  }

  function headline(): string {
    if (loading) return 'Reading update status…';
    if (action === 'check' || status?.status === 'checking') return 'Checking GitHub for updates…';
    if (status?.status === 'restarting') return 'Restarting Mallard…';
    if (status?.status === 'downloading') return `Downloading Mallard v${status.latest_version}…`;
    if (status?.status === 'verifying') return `Verifying Mallard v${status.latest_version}…`;
    if (status?.status === 'error') return 'Update status unavailable';
    if (status?.update_available && status.latest_version) return `Mallard v${status.latest_version} is available`;
    if (status) return `You're up to date (v${status.current_version})`;
    return 'Update status unavailable';
  }

  function statusMessage(): string {
    if (action === 'check') return 'Contacting the project’s stable GitHub release metadata…';
    if (action === 'install') return 'Preparing the signed update download…';
    if (status?.message) return status.message;
    if (loading) return 'Reading the running version and last check state.';
    return 'Check GitHub for a newer stable version.';
  }

  function progressLabel(): string {
    if (status?.status === 'restarting') return 'Restarting Mallard and waiting for the new version to respond…';
    if (status?.status === 'downloading') return `Downloading package ${Math.round(status.progress)}%`;
    if (status?.status === 'verifying') return `Verifying and extracting package ${Math.round(status.progress)}%`;
    return '';
  }

  function formatChecked(value: string | null | undefined): string {
    if (!value) return '';
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return '';
    return parsed.toLocaleString();
  }

  function showProgress(): boolean {
    return Boolean(
      status &&
        (status.status === 'downloading' ||
          status.status === 'verifying' ||
          status.status === 'restarting')
    );
  }
</script>

<section class="section" id="updates">
  <div class="section-head">
    <div>
      <h2 class="update-title">
        <RefreshCw size={15} />
        Updates
        {#if status}<span class="pill">v{status.current_version}</span>{/if}
      </h2>
      <p class="update-sub">
        Checks the latest stable Mallard release on GitHub in the background. Nothing is downloaded or installed until you approve it.
      </p>
    </div>
  </div>

  <div class="update-panel" role="status" aria-live="polite">
    <span class="update-icon" aria-hidden="true">
      {#if loading || action === 'check' || status?.status === 'checking'}
        <LoaderCircle size={17} class="spin" />
      {:else if status?.status === 'restarting' || status?.status === 'downloading' || status?.status === 'verifying'}
        <RotateCw size={17} class={status?.status === 'restarting' ? 'spin' : ''} />
      {:else if actionError || status?.error || status?.status === 'error'}
        <AlertTriangle size={17} class="danger" />
      {:else if status?.update_available}
        <Download size={17} class="available" />
      {:else}
        <CheckCircle2 size={17} class="ok" />
      {/if}
    </span>
    <div class="update-copy">
      <strong>{headline()}</strong>
      {#if actionError || status?.error}
        <p class="update-error" role="alert">{actionError || status?.error}</p>
      {:else}
        <p>{statusMessage()}</p>
      {/if}
      {#if showProgress() && status}
        <div class="update-progress">
          <div
            class="progress-track"
            role="progressbar"
            aria-label="Update progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.max(0, Math.min(100, status.status === 'restarting' ? 100 : Math.round(status.progress)))}
          >
            <div class="progress-fill" style={`width: ${Math.max(4, Math.min(100, status.status === 'restarting' ? 100 : status.progress))}%`}></div>
          </div>
          <span>{progressLabel()}</span>
        </div>
      {/if}
      {#if formatChecked(status?.last_checked)}
        <span class="update-checked">Last checked: {formatChecked(status?.last_checked)}</span>
      {/if}
    </div>
  </div>

  {#if status && !status.portable}
    <p class="update-note">
      <Info size={13} />
      <span>Development/source mode: automatic install is available only in the Windows portable build. You can still check GitHub and download the release manually.</span>
    </p>
  {/if}

  <div class="update-actions">
    <button
      type="button"
      class="btn"
      onclick={() => void handleCheck()}
      disabled={busyNow()}
    >
      {#if loading || action === 'check' || status?.status === 'checking'}
        <LoaderCircle size={13} class="spin" /> Checking…
      {:else}
        <RefreshCw size={13} /> Check for updates
      {/if}
    </button>

    {#if status?.update_available && status.portable && status.latest_version}
      <button
        type="button"
        class="btn btn-primary"
        onclick={() => void handleInstall()}
        disabled={busyNow()}
      >
        {#if action === 'install' || isBusy(status)}
          <LoaderCircle size={13} class="spin" />
          {status.status === 'restarting' ? 'Restarting…' : 'Updating…'}
        {:else}
          <Download size={13} /> Update to v{status.latest_version} and restart
        {/if}
      </button>
    {/if}

    {#if status?.releases_url}
      <a
        class="btn btn-ghost"
        href={status.release_url || status.manual_update_url || status.releases_url}
        target="_blank"
        rel="noreferrer"
      >
        <ExternalLink size={13} /> {status.update_available ? 'Release notes' : 'Releases'}
      </a>
    {/if}
  </div>

  <p class="update-trust">
    <ShieldCheck size={13} />
    <span>
      Packages are verified against an Ed25519-signed manifest and SHA-256 digest before anything is replaced. Downgrades are refused; if the new version fails to start, Mallard restores the previous files and keeps your profile data.
    </span>
  </p>
</section>

<style>
  .section { padding-bottom: 22px; margin-bottom: 20px; border-bottom: 1px solid var(--border); }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 10px; }
  .update-title { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  .update-title :global(svg) { color: var(--muted); }
  .update-sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; }
  .update-panel { display: flex; align-items: flex-start; gap: 11px; padding: 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
  .update-icon { flex: none; display: inline-flex; margin-top: 1px; color: var(--muted); }
  .update-icon :global(.ok) { color: var(--accent-bright); }
  .update-icon :global(.available) { color: var(--accent-bright); }
  .update-icon :global(.danger) { color: var(--danger); }
  .update-copy { flex: 1; min-width: 0; display: grid; gap: 4px; }
  .update-copy strong { font-size: 12.5px; font-weight: 610; color: var(--text); }
  .update-copy p { margin: 0; color: var(--muted); font-size: 11.5px; line-height: 1.5; }
  .update-copy .update-error { color: var(--danger); }
  .update-checked { color: var(--faint); font-size: 10.5px; }
  .update-progress { display: grid; gap: 4px; margin-top: 3px; }
  .update-progress span { color: var(--muted); font-size: 10.5px; }
  .progress-track { height: 6px; border-radius: 999px; background: var(--surface-active); overflow: hidden; }
  .progress-fill { height: 100%; border-radius: 999px; background: var(--accent); transition: width 0.25s ease; }
  .update-note { display: flex; align-items: flex-start; gap: 6px; margin: 9px 0 0; padding: 8px 9px; border: 1px dashed var(--border-strong); border-radius: 6px; color: var(--muted); font-size: 11px; line-height: 1.45; }
  .update-note :global(svg) { flex: none; margin-top: 1px; }
  .update-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 11px; }
  .update-trust { display: flex; align-items: flex-start; gap: 6px; margin: 10px 0 0; color: var(--faint); font-size: 10.5px; line-height: 1.5; }
  .update-trust :global(svg) { flex: none; margin-top: 1px; }
</style>
