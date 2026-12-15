<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    ChevronRight,
    FilePlus,
    FileText,
    Folder,
    FolderOpen,
    FolderPlus,
    HardDrive,
    LoaderCircle,
    LockKeyhole,
    Pencil,
    RefreshCw,
    RotateCcw,
    Save,
    Trash2,
    Upload
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { FileContent, FileEntry, FilesListing, ServerRow } from '../lib/types';
  import { bytes, formatDateTime } from '../lib/format';

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let listing = $state<FilesListing | null>(null);
  let loading = $state(true);
  let error = $state('');
  let denied = $state(false);
  let busy = $state<string | null>(null);

  let selected = $state<FileContent | null>(null);
  let editorContents = $state('');
  let editorLoading = $state(false);
  let editorError = $state('');
  let binaryError = $state('');
  let binaryPath = $state<string | null>(null);
  let dirty = $state(false);
  let saving = $state(false);
  let textareaEl = $state<HTMLTextAreaElement | null>(null);
  let uploadEl = $state<HTMLInputElement | null>(null);

  const displayName = $derived(listing ? server?.name ?? 'Server' : server?.name ?? 'Server');
  const currentPath = $derived(listing?.path ?? '');
  const crumbs = $derived.by(() => {
    const parts = currentPath.split('/').filter(Boolean);
    const out: { label: string; path: string }[] = [{ label: displayName, path: '' }];
    let acc = '';
    for (const part of parts) {
      acc = acc ? `${acc}/${part}` : part;
      out.push({ label: part, path: acc });
    }
    return out;
  });
  const selectedPath = $derived(selected?.path ?? binaryPath ?? '');

  function describeError(err: unknown): string {
    return err instanceof Error ? err.message : 'Operation failed';
  }

  async function loadDir(path = currentPath, silent = false) {
    if (!silent) loading = true;
    try {
      const data = await api<FilesListing>(`/servers/${serverId}/files?path=${encodeURIComponent(path)}`);
      listing = data;
      denied = false;
      error = '';
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (!listing && status === 403) denied = true;
      else if (!silent) toast(describeError(err), 'error');
      if (!silent) error = describeError(err);
    } finally {
      loading = false;
    }
  }

  async function maybeReloadCurrent() {
    if (listing?.path) await loadDir(listing.path, true);
  }

  $effect(() => {
    serverId;
    listing = null;
    selected = null;
    dirty = false;
    binaryError = '';
    binaryPath = null;
    denied = false;
    loadDir('');
  });

  function guardDirty(action: () => void | Promise<void>) {
    if (!dirty) {
      action();
      return;
    }
    requestConfirm({
      title: 'Discard unsaved changes?',
      body: `Unsaved edits to ${selected?.path ?? 'this file'} will be lost.`,
      target: displayName,
      confirmLabel: 'Discard changes',
      tone: 'danger',
      onConfirm: async () => {
        dirty = false;
        await action();
      }
    });
  }

  function openDir(path: string) {
    guardDirty(() => loadDir(path));
  }

  function openEntry(entry: FileEntry) {
    if (entry.type === 'dir') openDir(entry.path);
    else guardDirty(() => openFile(entry.path));
  }

  async function openFile(path: string) {
    editorLoading = true;
    editorError = '';
    binaryError = '';
    binaryPath = null;
    selected = null;
    try {
      const data = await api<FileContent>(`/servers/${serverId}/files/content?path=${encodeURIComponent(path)}`);
      selected = data;
      editorContents = data.contents;
      dirty = false;
      await tick();
      textareaEl?.focus();
    } catch (err) {
      const code = (err as { code?: string }).code;
      if (code === 'BINARY_FILE' || code === 'FILE_TOO_LARGE') {
        binaryPath = path;
        binaryError = describeError(err);
      } else {
        editorError = describeError(err);
        toast(editorError, 'error');
      }
    } finally {
      editorLoading = false;
    }
  }

  function closeEditor() {
    guardDirty(() => {
      selected = null;
      editorContents = '';
      dirty = false;
      binaryPath = null;
      binaryError = '';
      editorError = '';
    });
  }

  async function saveFile() {
    if (!selected || !dirty || saving) return;
    saving = true;
    try {
      await api(`/servers/${serverId}/files/save`, {
        method: 'POST',
        body: JSON.stringify({ path: selected.path, contents: editorContents })
      });
      const data = await api<FileContent>(`/servers/${serverId}/files/content?path=${encodeURIComponent(selected.path)}`);
      selected = data;
      editorContents = data.contents;
      dirty = false;
      toast(`Saved ${data.path}`, 'success');
      maybeReloadCurrent();
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      saving = false;
    }
  }

  function revertFile() {
    if (!selected || !dirty) return;
    editorContents = selected.contents;
    dirty = false;
    toast('Reverted unsaved changes', 'default');
  }

  function createEntry(directory: boolean) {
    requestConfirm({
      title: directory ? 'New folder' : 'New file',
      body: directory ? `Create a folder inside ${currentPath || 'the server root'}.` : `Create an empty file inside ${currentPath || 'the server root'}.`,
      target: displayName,
      confirmLabel: directory ? 'Create folder' : 'Create file',
      input: { label: 'Name', placeholder: directory ? 'plugins' : 'notes.txt', required: true },
      onConfirm: async (name) => {
        busy = 'create';
        try {
          await api(`/servers/${serverId}/files/create`, {
            method: 'POST',
            body: JSON.stringify({ parent: currentPath, name: (name ?? '').trim(), directory })
          });
          toast(`${directory ? 'Folder' : 'File'} created`, 'success');
          await loadDir(currentPath, true);
        } finally {
          busy = null;
        }
      }
    });
  }

  function renameEntry(entry: { path: string; name: string }) {
    const currentName = entry.name;
    requestConfirm({
      title: `Rename ${currentName}`,
      body: 'The file or folder keeps its contents and is moved within the same folder.',
      target: displayName,
      confirmLabel: 'Rename',
      input: { label: 'New name', placeholder: currentName, required: true, value: currentName },
      onConfirm: async (value) => {
        const newName = (value ?? '').trim();
        if (newName === currentName) return;
        busy = 'rename';
        try {
          await api(`/servers/${serverId}/files/rename`, {
            method: 'POST',
            body: JSON.stringify({ path: entry.path, new_name: newName })
          });
          toast(`Renamed to ${newName}`, 'success');
          if (selectedPath === entry.path || selectedPath.startsWith(entry.path + '/')) {
            selected = null;
            dirty = false;
            binaryPath = null;
            binaryError = '';
          }
          await loadDir(currentPath, true);
        } finally {
          busy = null;
        }
      }
    });
  }

  function deleteEntry(entry: { path: string; name: string; type?: string }) {
    requestConfirm({
      title: `Delete ${entry.name}?`,
      body: entry.type === 'dir' || (!entry.type)
        ? 'The folder and everything inside it will be permanently removed from the server directory. This cannot be undone unless a backup exists.'
        : 'The file will be permanently removed from the server directory. This cannot be undone unless a backup exists.',
      target: displayName,
      detail: `Path · ${entry.path}`,
      confirmLabel: 'Delete permanently',
      tone: 'danger',
      onConfirm: async () => {
        busy = 'delete';
        try {
          await api(`/servers/${serverId}/files/delete`, {
            method: 'POST',
            body: JSON.stringify({ paths: [entry.path] })
          });
          toast(`Deleted ${entry.path}`, 'success');
          if (selectedPath === entry.path || selectedPath.startsWith(entry.path + '/')) {
            selected = null;
            editorContents = '';
            dirty = false;
            binaryPath = null;
            binaryError = '';
            editorError = '';
          }
          await loadDir(currentPath, true);
          onRefresh();
        } finally {
          busy = null;
        }
      }
    });
  }

  function deleteSelected() {
    const path = selectedPath;
    if (!path) return;
    const name = path.split('/').pop() ?? path;
    deleteEntry({ path, name, type: selected ? 'file' : 'file' });
  }

  async function onUploadChange(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) {
      toast('Uploads are limited to 25 MB in this stage', 'error');
      return;
    }
    busy = 'upload';
    try {
      const buf = await file.arrayBuffer();
      const arr = new Uint8Array(buf);
      let binary = '';
      const chunk = 0x8000;
      for (let i = 0; i < arr.length; i += chunk) {
        binary += String.fromCharCode(...arr.subarray(i, i + chunk));
      }
      await api(`/servers/${serverId}/files/upload`, {
        method: 'POST',
        body: JSON.stringify({ parent: currentPath, name: file.name, data_base64: btoa(binary) })
      });
      toast(`Uploaded ${file.name}`, 'success');
      await loadDir(currentPath, true);
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      busy = null;
    }
  }

  function onTextareaKeydown(e: KeyboardEvent) {
    if (e.key === 'Tab') {
      e.preventDefault();
      const ta = e.currentTarget as HTMLTextAreaElement;
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      editorContents = editorContents.slice(0, start) + '  ' + editorContents.slice(end);
      dirty = true;
      tick().then(() => {
        ta.selectionStart = ta.selectionEnd = start + 2;
      });
    }
  }

  function onGlobalKey(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && selected && dirty) {
      e.preventDefault();
      saveFile();
    }
  }

  function onBeforeUnload(e: BeforeUnloadEvent) {
    if (dirty) {
      e.preventDefault();
      e.returnValue = '';
    }
  }

  onMount(() => {
    window.addEventListener('keydown', onGlobalKey);
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => {
      window.removeEventListener('keydown', onGlobalKey);
      window.removeEventListener('beforeunload', onBeforeUnload);
    };
  });
</script>

<svelte:head><title>{displayName} · Files · Mallard</title></svelte:head>

<div class="files-page">
  <header class="page-head">
    <div>
      <div class="title-line">
        <h1>Files</h1>
        <span class="pill">{displayName}</span>
        {#if dirty}<span class="pill pill-warn">Unsaved changes</span>{/if}
      </div>
      <p class="head-sub">Server directory browser and text editor · {listing?.entries.length ?? 0} items in current folder{#if listing?.truncated} (showing first 2000){/if}</p>
    </div>
    <div class="head-actions">
      <button class="icon-btn" onclick={() => loadDir(currentPath, true)} aria-label="Refresh files" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
      <button class="btn" onclick={() => createEntry(false)} disabled={denied || busy !== null || !listing}><FilePlus size={13} /> New file</button>
      <button class="btn" onclick={() => createEntry(true)} disabled={denied || busy !== null || !listing}><FolderPlus size={13} /> New folder</button>
      <button class="btn" onclick={() => uploadEl?.click()} disabled={denied || busy !== null || !listing}>
        {#if busy === 'upload'}<LoaderCircle size={13} class="spin" /> Uploading…{:else}<Upload size={13} /> Upload{/if}
      </button>
      <input bind:this={uploadEl} type="file" class="hidden-input" onchange={onUploadChange} aria-hidden="true" tabindex="-1" />
    </div>
  </header>

  {#if denied}
    <div class="state">
      <LockKeyhole size={22} />
      <h2>File access restricted</h2>
      <p>Your role does not have the Files permission on this server. Ask an administrator to update your Crafty role.</p>
    </div>
  {:else if error && !listing}
    <div class="state">
      <AlertTriangle size={22} />
      <h2>Could not load server files</h2>
      <p>{error}</p>
      <button class="btn" onclick={() => loadDir('')}>Try again</button>
    </div>
  {:else}
    <div class="files-body">
      <section class="browser" aria-label="Server files">
        <div class="crumbs">
          {#if listing?.parent !== null && listing?.parent !== undefined}
            <button class="icon-btn up-btn" onclick={() => openDir(listing!.parent ?? '')} title="Up one folder" aria-label="Up one folder"><ChevronRight size={15} class="up-icon" /></button>
          {/if}
          {#each crumbs as crumb, i (crumb.path)}
            {#if i > 0}<ChevronRight size={12} class="crumb-sep" />{/if}
            <button class="crumb" class:current={i === crumbs.length - 1} onclick={() => openDir(crumb.path)} disabled={i === crumbs.length - 1}>
              {#if i === 0}<HardDrive size={13} />{/if}{crumb.label}
            </button>
          {/each}
        </div>
        {#if loading && !listing}
          <div class="loading"><LoaderCircle size={16} class="spin" /> Loading folder…</div>
        {:else if listing && listing.entries.length === 0}
          <div class="empty-dir">
            <FolderOpen size={20} />
            <p>This folder is empty. Create a file or upload content above.</p>
          </div>
        {:else if listing}
          <div class="entry-list scroll-thin">
            {#each listing.entries as entry (entry.path)}
              <div
                class="entry-row"
                class:selected={selectedPath === entry.path || selectedPath.startsWith(entry.path + '/') && selectedPath !== ''}
                role="button"
                tabindex="0"
                onclick={() => openEntry(entry)}
                onkeydown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openEntry(entry); } }}
              >
                <span class="entry-icon" class:dir={entry.type === 'dir'}>
                  {#if entry.type === 'dir'}<Folder size={15} />{:else}<FileText size={15} />{/if}
                </span>
                <span class="entry-main">
                  <span class="entry-name">{entry.name}</span>
                  <span class="entry-meta">
                    {#if entry.type === 'dir'}Folder{:else}{bytes(entry.size_bytes)}{/if}
                    <span class="meta-sep">·</span>{formatDateTime(entry.modified_at)}
                  </span>
                </span>
                <span class="entry-actions">
                  <button class="mini-btn" onclick={(e) => { e.stopPropagation(); renameEntry(entry); }} aria-label={`Rename ${entry.name}`} title="Rename"><Pencil size={13} /></button>
                  <button class="mini-btn danger" onclick={(e) => { e.stopPropagation(); deleteEntry(entry); }} aria-label={`Delete ${entry.name}`} title="Delete"><Trash2 size={13} /></button>
                </span>
              </div>
            {/each}
          </div>
        {/if}
      </section>

      <section class="editor-pane" aria-label="File editor">
        {#if editorLoading}
          <div class="editor-empty"><LoaderCircle size={18} class="spin" /><span>Opening file…</span></div>
        {:else if binaryError && binaryPath}
          <div class="editor-empty">
            <FileText size={22} />
            <strong>Preview unavailable</strong>
            <p>{binaryError}</p>
            <code class="path-code">{binaryPath}</code>
            <div class="empty-actions">
              <button class="btn small" onclick={() => renameEntry({ path: binaryPath!, name: binaryPath!.split('/').pop() ?? '' })}><Pencil size={12} /> Rename</button>
              <button class="btn small btn-danger" onclick={deleteSelected}><Trash2 size={12} /> Delete</button>
            </div>
          </div>
        {:else if editorError}
          <div class="editor-empty">
            <AlertTriangle size={22} />
            <strong>Could not open file</strong>
            <p>{editorError}</p>
          </div>
        {:else if selected}
          <div class="editor-toolbar">
            <div class="editor-title">
              <FileText size={14} />
              <span class="mono path-text">{selected.path}</span>
              {#if dirty}<span class="dirty-dot" title="Unsaved changes"></span>{/if}
            </div>
            <div class="editor-actions">
              <button class="btn small" onclick={revertFile} disabled={!dirty || saving} title="Revert unsaved edits"><RotateCcw size={12} /> Revert</button>
              <button class="btn small btn-primary" onclick={saveFile} disabled={!dirty || saving}>
                {#if saving}<LoaderCircle size={12} class="spin" /> Saving…{:else}<Save size={12} /> Save{/if}
              </button>
              <button class="btn small" onclick={() => renameEntry({ path: selected!.path, name: selected!.path.split('/').pop() ?? '' })}><Pencil size={12} /> Rename</button>
              <button class="btn small btn-danger" onclick={deleteSelected}><Trash2 size={12} /> Delete</button>
              <button class="btn small btn-ghost" onclick={closeEditor}>Close</button>
            </div>
          </div>
          <div class="editor-meta">
            <span>{bytes(selected.size_bytes)}</span>
            <span class="meta-sep">·</span>
            <span>Modified {formatDateTime(selected.modified_at)}</span>
            <span class="meta-sep">·</span>
            <span>UTF-8 text · Ctrl/Cmd+S saves · Tab inserts two spaces</span>
            {#if dirty}<span class="unsaved-note">Edited locally</span>{/if}
          </div>
          <textarea
            bind:this={textareaEl}
            class="editor-area mono scroll-thin"
            bind:value={editorContents}
            oninput={() => (dirty = true)}
            onkeydown={onTextareaKeydown}
            spellcheck="false"
            autocapitalize="off"
            autocorrect="off"
            wrap="off"
            aria-label={`Contents of ${selected.path}`}
          ></textarea>
        {:else}
          <div class="editor-empty">
            <FolderOpen size={22} />
            <strong>Select a file to view or edit</strong>
            <p>Text files up to 512 KB open in the editor. Binary folders and large files remain visible in the browser; deletion and rename work everywhere.</p>
          </div>
        {/if}
      </section>
    </div>
  {/if}
</div>

<style>
  .files-page { height: 100%; min-height: 0; display: flex; flex-direction: column; padding: 18px 22px 16px; max-width: 1320px; margin: 0 auto; }
  .page-head { flex: none; display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; padding-bottom: 12px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 20px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 4px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: 6px; flex: none; }
  .hidden-input { display: none; }
  .files-body { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(280px, 350px) minmax(0, 1fr); border-top: 1px solid var(--border); }
  .browser { min-height: 0; display: flex; flex-direction: column; padding-right: 16px; border-right: 1px solid var(--border); }
  .crumbs { flex: none; display: flex; align-items: center; gap: 2px; min-height: 38px; padding: 5px 0; overflow-x: auto; scrollbar-width: none; }
  .crumbs::-webkit-scrollbar { display: none; }
  .up-btn { flex: none; width: 24px; height: 24px; }
  .up-icon { transform: rotate(-90deg); }
  .crumb { display: inline-flex; align-items: center; gap: 4px; flex: none; padding: 3px 6px; border: none; border-radius: 5px; background: transparent; color: var(--muted); font-size: 11.5px; font-weight: 550; white-space: nowrap; }
  .crumb:hover:not(:disabled) { background: var(--surface-hover); color: var(--text); }
  .crumb.current { color: var(--text); cursor: default; }
  .crumb-sep { color: var(--faint); flex: none; }
  .entry-list { flex: 1; min-height: 0; overflow-y: auto; margin: 0 -4px; padding: 0 0 12px; display: grid; align-content: start; gap: 1px; }
  .entry-row { display: flex; align-items: center; gap: 8px; min-height: 40px; padding: 5px 6px; border: 1px solid transparent; border-radius: 7px; cursor: pointer; outline: none; }
  .entry-row:hover, .entry-row:focus-visible { background: var(--surface-hover); border-color: var(--border); }
  .entry-row.selected { background: var(--accent-soft); border-color: var(--accent-border); }
  .entry-icon { width: 26px; height: 26px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 6px; background: var(--bg-elevated); border: 1px solid var(--border); color: var(--muted); }
  .entry-icon.dir { color: var(--accent-bright); border-color: var(--accent-border); background: var(--accent-soft); }
  .entry-main { flex: 1; min-width: 0; display: grid; gap: 1px; }
  .entry-name { font-size: 12.5px; font-weight: 560; color: var(--text-soft); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .entry-meta { color: var(--faint); font-size: 10.5px; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .meta-sep { margin: 0 5px; color: var(--faint); }
  .entry-actions { display: flex; align-items: center; gap: 1px; flex: none; opacity: 0.35; transition: opacity 100ms ease; }
  .entry-row:hover .entry-actions, .entry-row:focus-visible .entry-actions, .entry-row.selected .entry-actions { opacity: 1; }
  .mini-btn { width: 24px; height: 24px; display: inline-flex; align-items: center; justify-content: center; border: none; border-radius: 5px; background: transparent; color: var(--muted); }
  .mini-btn:hover { background: var(--surface-active); color: var(--text); }
  .mini-btn.danger:hover { background: var(--danger-soft); color: var(--danger); }
  .editor-pane { min-width: 0; min-height: 0; display: flex; flex-direction: column; padding-left: 18px; }
  .editor-toolbar { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding: 8px 0 7px; }
  .editor-title { display: flex; align-items: center; gap: 6px; min-width: 0; color: var(--muted); }
  .path-text { color: var(--text-soft); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: min(46vw, 420px); }
  .dirty-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--warn); flex: none; }
  .editor-actions { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .editor-meta { flex: none; display: flex; align-items: center; flex-wrap: wrap; gap: 1px; padding: 0 0 8px; color: var(--faint); font-size: 11px; }
  .unsaved-note { margin-left: 8px; color: var(--warn); font-weight: 560; }
  .editor-area { flex: 1; min-height: 0; width: 100%; resize: none; border: 1px solid var(--border); border-radius: 8px; background: var(--bg-elevated); color: var(--text); padding: 12px 13px; font-size: 12.5px; line-height: 1.6; outline: none; tab-size: 2; white-space: pre; }
  .editor-area:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .editor-empty { flex: 1; display: grid; align-content: center; justify-items: center; gap: 7px; text-align: center; color: var(--muted); padding: 24px; }
  .editor-empty :global(svg) { color: var(--faint); }
  .editor-empty strong { color: var(--text-soft); font-size: 13px; font-weight: 600; }
  .editor-empty p { margin: 0; max-width: 420px; font-size: 12px; line-height: 1.55; }
  .path-code { font-family: var(--font-mono); font-size: 11px; color: var(--text-soft); background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 5px; padding: 3px 7px; max-width: 100%; overflow-wrap: anywhere; }
  .empty-actions { display: flex; gap: 6px; margin-top: 4px; }
  .empty-dir { flex: 1; display: grid; align-content: center; justify-items: center; gap: 7px; color: var(--muted); text-align: center; padding: 24px; }
  .empty-dir p { margin: 0; font-size: 12px; max-width: 230px; line-height: 1.5; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 28px 8px; color: var(--muted); font-size: 12.5px; }
  .state { margin: 48px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state :global(svg) { color: var(--faint); }
  .state h2 { font-size: 16px; margin: 4px 0 0; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  @media (max-width: 900px) {
    .files-page { padding: 14px 14px 12px; overflow-y: auto; display: block; }
    .page-head { flex-direction: column; }
    .head-actions { justify-content: flex-start; }
    .files-body { display: flex; flex-direction: column; border-top: 1px solid var(--border); margin-top: 4px; }
    .browser { max-height: 38vh; padding-right: 0; border-right: none; border-bottom: 1px solid var(--border); padding-bottom: 8px; }
    .editor-pane { padding-left: 0; padding-top: 12px; min-height: 55vh; }
    .editor-area { min-height: 45vh; }
  }
</style>
