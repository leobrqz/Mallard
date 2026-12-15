<script lang="ts">
  import { AlertTriangle, LoaderCircle } from '@lucide/svelte';
  import { ui, runConfirm } from '../lib/ui.svelte';

  function close() {
    if (!ui.confirmBusy) ui.confirm = null;
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape' && ui.confirm) close();
  }
</script>

<svelte:window onkeydown={onKey} />

{#if ui.confirm}
  <div class="dialog-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) close(); }}>
    <div class="dialog animate-pop" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-body">
      <div class="dialog-head">
        <span class="dialog-icon" class:danger={ui.confirm.tone === 'danger'}>
          <AlertTriangle size={17} />
        </span>
        <div>
          <h2 id="confirm-title">{ui.confirm.title}</h2>
          {#if ui.confirm.target}<p class="dialog-target">Target · {ui.confirm.target}</p>{/if}
        </div>
      </div>
      <p id="confirm-body" class="dialog-body">{ui.confirm.body}</p>
      {#if ui.confirm.detail}
        <div class="dialog-detail">{ui.confirm.detail}</div>
      {/if}
      {#if ui.confirm.input}
        <label class="dialog-field">
          <span>{ui.confirm.input.label}</span>
          <input
            type="text"
            bind:value={ui.confirmText}
            placeholder={ui.confirm.input.placeholder ?? ''}
            maxlength="120"
            onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); runConfirm(); } }}
          />
        </label>
      {/if}
      <div class="dialog-actions">
        <button class="btn" onclick={close} disabled={ui.confirmBusy}>Cancel</button>
        <button
          class="btn"
          class:btn-danger={ui.confirm.tone === 'danger'}
          class:btn-primary={ui.confirm.tone !== 'danger'}
          onclick={runConfirm}
          disabled={ui.confirmBusy}
        >
          {#if ui.confirmBusy}<LoaderCircle size={14} class="spin" /> Working…{:else}{ui.confirm.confirmLabel}{/if}
        </button>
      </div>
    </div>
  </div>
{/if}

<style>
  .dialog-overlay {
    position: fixed;
    inset: 0;
    z-index: 120;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
    background: rgba(2, 6, 5, 0.6);
    backdrop-filter: blur(4px);
  }
  .dialog {
    width: min(430px, 100%);
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: 11px;
    padding: 18px;
    box-shadow: var(--shadow);
  }
  .dialog-head {
    display: flex;
    align-items: flex-start;
    gap: 11px;
  }
  .dialog-icon {
    width: 32px;
    height: 32px;
    flex: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 8px;
    background: var(--accent-soft);
    color: var(--accent-bright);
  }
  .dialog-icon.danger {
    background: var(--danger-soft);
    color: var(--danger);
  }
  h2 {
    margin: 3px 0 0;
    font-size: 15px;
    font-weight: 620;
    letter-spacing: -0.015em;
  }
  .dialog-target {
    margin: 2px 0 0;
    color: var(--muted);
    font-size: 11.5px;
  }
  .dialog-body {
    margin: 13px 0 0;
    color: var(--text-soft);
    font-size: 13px;
    line-height: 1.55;
  }
  .dialog-detail {
    margin-top: 11px;
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg-elevated);
    color: var(--muted);
    font-size: 12px;
  }
  .dialog-field {
    display: grid;
    gap: 6px;
    margin-top: 12px;
    font-size: 11.5px;
    font-weight: 560;
    color: var(--muted);
  }
  .dialog-field input {
    width: 100%;
    height: 34px;
  }
  .dialog-actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 18px;
  }
  .spin {
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
</style>
