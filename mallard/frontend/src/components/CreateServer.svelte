<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    Archive,
    ArrowLeft,
    LoaderCircle,
    Plus,
    RefreshCw,
    ShieldAlert,
    Upload
  } from '@lucide/svelte';
  import { api, apiV2, ApiError } from '../lib/api';
  import { navigate } from '../lib/router.svelte';
  import { toast } from '../lib/ui.svelte';
  import { bytes, relativeTime } from '../lib/format';
  import type { MeData, ServerOptionsData } from '../lib/types';

  let { me, onRefresh }: { me: MeData; onRefresh?: () => Promise<void> | void } = $props();

  const FALLBACK_PLATFORMS: ServerOptionsData['platforms'] = [
    { id: 'minecraft_java', label: 'Minecraft Java', monitoring_type: 'minecraft_java', default_port: 25565, modes: ['download', 'import'] },
    { id: 'minecraft_bedrock', label: 'Minecraft Bedrock', monitoring_type: 'minecraft_bedrock', default_port: 19132, modes: ['download', 'import'] },
    { id: 'hytale', label: 'Hytale', monitoring_type: 'hytale', default_port: 5520, modes: ['download', 'import'] },
    { id: 'steam_cmd', label: 'SteamCMD', monitoring_type: 'steam_cmd', default_port: 25565, modes: ['download'] },
    { id: 'custom', label: 'Custom process', monitoring_type: 'none', default_port: 0, modes: ['raw', 'import'] }
  ];

  let options = $state<ServerOptionsData | null>(null);
  let loading = $state(true);
  let denied = $state(false);
  let loadError = $state('');
  let initialized = false;

  let platform = $state('minecraft_java');
  let mode = $state('download');

  let name = $state('');
  let host = $state('127.0.0.1');
  let port = $state(25565);
  let autostart = $state(false);
  let autostartDelay = $state(10);
  let crashDetection = $state(false);
  let selectedRoles = $state<number[]>([]);
  let agreeEula = $state(false);

  let category = $state('');
  let typeId = $state('');
  let version = $state('');
  let memMin = $state(1);
  let memMax = $state(2);

  let archiveName = $state('');
  let archivePath = $state('');
  let jarfile = $state('server.jar');
  let executable = $state('');
  let command = $state('');
  let steamAppId = $state('');

  let fileInputEl = $state<HTMLInputElement | null>(null);
  let selectedFile = $state<File | null>(null);
  let uploadBusy = $state(false);
  let uploadProgress = $state(0);
  let uploadError = $state('');
  let uploadMessage = $state('');

  let formError = $state('');
  let submitting = $state(false);

  const platforms = $derived(options?.platforms?.length ? options.platforms : FALLBACK_PLATFORMS);
  const currentModes = $derived.by(() => {
    const p = platforms.find((x) => x.id === platform);
    return p?.modes?.length ? p.modes : ['download'];
  });
  const isCustom = $derived(platform === 'custom');
  const isJava = $derived(platform === 'minecraft_java');
  const isBedrock = $derived(platform === 'minecraft_bedrock');
  const isHytale = $derived(platform === 'hytale');
  const isSteam = $derived(platform === 'steam_cmd');
  const isImport = $derived(mode === 'import');
  const showEula = $derived(!isCustom);
  const eulaRequired = $derived(isBedrock || isHytale || isSteam);
  const showMemory = $derived(isJava || isHytale);
  const showArchive = $derived(isImport);
  const showJarfile = $derived(isJava && mode === 'import');
  const showExecutable = $derived((isBedrock || isHytale) && mode === 'import');
  const showSteamApp = $derived(isSteam && mode === 'download');
  const showJavaBuilds = $derived(isJava && mode === 'download');
  const categories = $derived(options?.minecraft_java?.categories ?? []);
  const currentCategory = $derived(categories.find((c) => c.id === category) ?? null);
  const currentType = $derived(currentCategory?.types.find((t) => t.id === typeId) ?? null);
  const javaCacheEmpty = $derived(showJavaBuilds && !categories.some((c) => (c.types?.length ?? 0) > 0));
  const showRoles = $derived(me.user.superuser && (options?.roles?.length ?? 0) > 0);
  const submitDisabled = $derived(submitting || uploadBusy || javaCacheEmpty);
  const executablePlaceholder = $derived(isBedrock ? 'bedrock_server.exe' : 'Server/HytaleServer.jar');
  const commandPlaceholder = $derived(isCustom ? 'caddy start' : 'LD_LIBRARY_PATH=. ./bedrock_server');

  function prettify(id: string): string {
    return id
      .replaceAll('_', ' ')
      .replaceAll('-', ' ')
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function chooseVersion(versions: string[]): string {
    if (!versions.length) return '';
    if (versions.includes('1.21.4')) return '1.21.4';
    return versions[0];
  }

  function applyCategory(catId: string) {
    category = catId;
    const cat = options?.minecraft_java?.categories.find((c) => c.id === catId);
    if (!cat) {
      typeId = '';
      version = '';
      return;
    }
    const preferred = cat.types.find((t) => t.id.toLowerCase() === 'paper') ?? cat.types[0];
    typeId = preferred?.id ?? '';
    version = chooseVersion(preferred?.versions ?? []);
  }

  function applyType(nextTypeId: string) {
    typeId = nextTypeId;
    const cat = options?.minecraft_java?.categories.find((c) => c.id === category);
    const type = cat?.types.find((t) => t.id === nextTypeId);
    version = chooseVersion(type?.versions ?? []);
  }

  function selectPlatform(id: string) {
    if (submitting || uploadBusy) return;
    platform = id;
    formError = '';
    uploadError = '';
    uploadMessage = '';
    const p = platforms.find((x) => x.id === id);
    const modes = p?.modes?.length ? p.modes : ['download'];
    mode = modes[0];
    if (id !== 'custom') {
      port = p?.default_port ?? options?.defaults?.ports?.[id] ?? port;
      if (!port || port <= 0) port = options?.defaults?.ports?.[id] ?? 25565;
    }
    agreeEula = false;
  }

  function selectMode(nextMode: string) {
    if (submitting || uploadBusy) return;
    mode = nextMode;
    formError = '';
    uploadError = '';
    uploadMessage = '';
  }

  function toggleRole(roleId: number) {
    if (selectedRoles.includes(roleId)) selectedRoles = selectedRoles.filter((id) => id !== roleId);
    else selectedRoles = [...selectedRoles, roleId];
  }

  function initializeFromOptions(data: ServerOptionsData) {
    host = data.defaults?.host || '127.0.0.1';
    memMin = data.defaults?.mem_min ?? 1;
    memMax = data.defaults?.mem_max ?? 2;
    const first = data.platforms?.[0];
    platform = first?.id ?? 'minecraft_java';
    const modes = first?.modes?.length ? first.modes : ['download'];
    mode = modes[0];
    port = first?.default_port ?? data.defaults?.ports?.[platform] ?? 25565;
    const cats = data.minecraft_java?.categories ?? [];
    const cat = cats.find((c) => (c.types?.length ?? 0) > 0) ?? cats[0];
    if (cat) applyCategory(cat.id);
    else {
      category = '';
      typeId = '';
      version = '';
    }
    const firstImport = data.imports?.[0];
    if (firstImport) archiveName = firstImport.name;
  }

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      const data = await api<ServerOptionsData>('/server-options');
      options = data;
      if (data.can_create === false) {
        denied = true;
      } else {
        denied = false;
      }
      loadError = '';
      if (!initialized) {
        initialized = true;
        initializeFromOptions(data);
      }
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 403) denied = true;
      else if (!options) loadError = err instanceof Error ? err.message : 'Could not load server creation options';
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void load();
  });

  function onFileChange(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    selectedFile = input.files?.[0] ?? null;
    uploadError = '';
    uploadMessage = '';
    uploadProgress = 0;
  }

  function uploadErrorMessage(body: any, fallback: string): string {
    return String(body?.data?.message ?? body?.error_data ?? body?.error ?? fallback);
  }

  async function uploadArchive() {
    if (!selectedFile || uploadBusy || submitting) return;
    uploadError = '';
    uploadMessage = '';
    const file = selectedFile;
    if (!file.name.toLowerCase().endsWith('.zip')) {
      uploadError = 'Choose a .zip server archive.';
      return;
    }
    if (file.size <= 0) {
      uploadError = 'Choose a non-empty .zip server archive.';
      return;
    }
    if (options?.max_upload_bytes && file.size > options.max_upload_bytes) {
      uploadError = `Archive is larger than the ${bytes(options.max_upload_bytes)} upload limit.`;
      return;
    }
    if (!crypto?.subtle) {
      uploadError = 'Uploads require a secure HTTPS page context.';
      return;
    }
    uploadBusy = true;
    uploadProgress = 0;
    const chunkSize = 5 * 1024 * 1024;
    const totalChunks = Math.max(1, Math.ceil(file.size / chunkSize));
    const fileId = typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `upload-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const url = '/api/v2/servers/import/upload/';
    const baseHeaders: Record<string, string> = {
      chunked: 'true',
      fileSize: String(file.size),
      totalChunks: String(totalChunks),
      fileName: file.name,
      location: '',
      fileId
    };
    try {
      const initRes = await fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: baseHeaders
      });
      const initJson = await initRes.json().catch(() => null);
      if (!initRes.ok || initJson?.status !== 'ok') {
        throw new Error(uploadErrorMessage(initJson, `Upload failed (HTTP ${initRes.status})`));
      }
      for (let i = 0; i < totalChunks; i++) {
        const start = i * chunkSize;
        const end = Math.min(file.size, start + chunkSize);
        const chunk = file.slice(start, end);
        const buffer = await chunk.arrayBuffer();
        const digest = await crypto.subtle.digest('SHA-256', buffer);
        const hashHex = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
        const res = await fetch(url, {
          method: 'POST',
          credentials: 'same-origin',
          headers: { ...baseHeaders, chunkId: String(i), chunkHash: hashHex },
          body: chunk
        });
        const json = await res.json().catch(() => null);
        if (!res.ok || (json?.status !== 'partial' && json?.status !== 'completed')) {
          throw new Error(uploadErrorMessage(json, `Chunk ${i + 1} failed (HTTP ${res.status})`));
        }
        uploadProgress = Math.round(((i + 1) / totalChunks) * 100);
      }
      const entry = { name: file.name, size_bytes: file.size, modified_at: new Date().toISOString() };
      if (options) {
        options = {
          ...options,
          imports: [entry, ...(options.imports ?? []).filter((item) => item.name !== file.name)]
        };
      }
      archiveName = file.name;
      uploadMessage = `Uploaded ${file.name}`;
      selectedFile = null;
      if (fileInputEl) fileInputEl.value = '';
    } catch (err) {
      uploadError = err instanceof Error ? err.message : 'Upload failed';
    } finally {
      uploadBusy = false;
    }
  }

  function buildPayload(): Record<string, unknown> | string {
    const serverName = name.trim();
    if (serverName.length < 2 || serverName.length > 64) return 'Server name must be 2-64 characters.';
    if (/[\/\\#]/.test(serverName)) return 'Server name cannot contain /, \\ or #.';
    const delay = Number(autostartDelay);
    if (!Number.isFinite(delay) || delay < 0) return 'Autostart delay must be 0 or more seconds.';

    let hostValue = '';
    let portValue = 0;
    if (!isCustom) {
      hostValue = host.trim();
      if (!hostValue) return 'Monitoring host is required.';
      portValue = Number(port);
      if (!Number.isInteger(portValue) || portValue < 1 || portValue > 65535) {
        return 'Port must be an integer between 1 and 65535.';
      }
    }

    const monitoringType = isCustom ? 'none' : platform;
    const payload: Record<string, unknown> = {
      name: serverName,
      monitoring_type: monitoringType,
      create_type: platform,
      stop_command: '',
      log_location: '',
      autostart: Boolean(autostart),
      autostart_delay: delay,
      crashdetection: Boolean(crashDetection)
    };
    if (selectedRoles.length) payload.roles = selectedRoles.map((id) => Number(id));
    if (!isCustom) {
      const monitoring = { host: hostValue, port: portValue };
      if (isJava) payload.minecraft_java_monitoring_data = monitoring;
      else if (isBedrock) payload.minecraft_bedrock_monitoring_data = monitoring;
      else if (isHytale) payload.hytale_monitoring_data = monitoring;
      else if (isSteam) payload.steam_cmd_monitoring_data = monitoring;
    }

    const memMinValue = Number(memMin);
    const memMaxValue = Number(memMax);
    if (showMemory) {
      if (!Number.isFinite(memMinValue) || !Number.isFinite(memMaxValue) || memMinValue <= 0 || memMaxValue <= 0) {
        return 'Memory values must be greater than 0 GiB.';
      }
      if (memMinValue > memMaxValue) return 'Minimum memory cannot exceed maximum memory.';
    }

    if (eulaRequired && !agreeEula) {
      return isSteam
        ? 'Accept the SteamCMD/server license terms to continue.'
        : 'Accept the Minecraft EULA to continue.';
    }
    if (isImport && !archiveName) return 'Choose or upload a server archive.';
    if (isImport && !isJava && !isBedrock && !isHytale && !isCustom) return 'This platform does not support archive import.';

    const archivePathValue = archivePath.trim();
    const commandValue = command.trim();

    if (isJava) {
      if (mode === 'download') {
        if (javaCacheEmpty || !category || !typeId || !version) {
          return 'No cached server builds are available. Upload/import a server archive or use the CLI/API after cache refresh.';
        }
        payload.minecraft_java_create_data = {
          create_type: 'download_jar',
          download_jar_create_data: {
            category,
            type: typeId,
            version,
            mem_min: memMinValue,
            mem_max: memMaxValue,
            server_properties_port: portValue,
            agree_to_eula: Boolean(agreeEula)
          }
        };
      } else {
        const jar = jarfile.trim();
        if (!jar) return 'JAR file is required.';
        payload.minecraft_java_create_data = {
          create_type: 'import_server',
          import_server_create_data: {
            archive_name: archiveName,
            archive_internal_path: archivePathValue,
            jarfile: jar,
            mem_min: memMinValue,
            mem_max: memMaxValue,
            server_properties_port: portValue,
            agree_to_eula: Boolean(agreeEula)
          }
        };
      }
    } else if (isBedrock) {
      if (mode === 'download') {
        payload.minecraft_bedrock_create_data = {
          create_type: 'download_exe',
          download_exe_create_data: { agree_to_eula: true }
        };
      } else {
        const exe = executable.trim();
        if (!exe) return 'Executable is required.';
        const importData: Record<string, unknown> = {
          archive_name: archiveName,
          archive_internal_path: archivePathValue,
          executable: exe
        };
        if (commandValue) importData.command = commandValue;
        payload.minecraft_bedrock_create_data = {
          create_type: 'import_server',
          import_server_create_data: importData
        };
      }
    } else if (isHytale) {
      if (mode === 'download') {
        payload.hytale_create_data = {
          create_type: 'download_exe',
          download_exe_create_data: {
            mem_min: memMinValue,
            mem_max: memMaxValue,
            agree_to_eula: true
          }
        };
      } else {
        const exe = executable.trim();
        if (!exe) return 'Executable is required.';
        const importData: Record<string, unknown> = {
          archive_name: archiveName,
          archive_internal_path: archivePathValue,
          executable: exe,
          mem_min: memMinValue,
          mem_max: memMaxValue
        };
        if (commandValue) importData.command = commandValue;
        payload.hytale_create_data = {
          create_type: 'import_server',
          import_server_create_data: importData
        };
      }
    } else if (isSteam) {
      const appId = Number(steamAppId);
      if (!Number.isInteger(appId) || appId <= 0) return 'Enter a valid Steam App ID.';
      payload.steam_cmd_create_data = {
        create_type: 'download_exe',
        download_exe_create_data: { app_id: appId, agree_to_eula: true }
      };
    } else if (isCustom) {
      if (!commandValue) return 'Command is required.';
      const custom: Record<string, unknown> = {
        working_directory: '',
        executable_update: { enabled: false, file: '', url: '' }
      };
      if (mode === 'raw') {
        custom.create_type = 'raw_exec';
        custom.raw_exec_create_data = { command: commandValue };
      } else {
        custom.create_type = 'import_server';
        custom.import_server_create_data = {
          archive_name: archiveName,
          archive_internal_path: archivePathValue,
          command: commandValue
        };
      }
      payload.custom_create_data = custom;
    } else {
      return 'Unsupported server platform.';
    }
    return payload;
  }

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (submitting || uploadBusy) return;
    formError = '';
    const payload = buildPayload();
    if (typeof payload === 'string') {
      formError = payload;
      return;
    }
    submitting = true;
    try {
      const res = await apiV2<{ new_server_id: string; new_server_uuid?: string }>('/servers/', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      const serverName = String(payload.name ?? name.trim());
      toast(`Server ${serverName} created`, 'success');
      window.dispatchEvent(new CustomEvent('mallard-server-created', { detail: res?.new_server_id }));
      await onRefresh?.();
      if (res?.new_server_id) navigate(`/mallard/servers/${res.new_server_id}/overview`);
      else navigate('/mallard/servers');
    } catch (err) {
      formError = err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Could not create server';
    } finally {
      submitting = false;
    }
  }
</script>

<svelte:head><title>Create server · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div class="head-title">
        <button class="btn back-btn" onclick={() => navigate('/mallard/servers')}><ArrowLeft size={13} /> Back to servers</button>
        <div>
          <div class="title-line">
            <h1>Create server</h1>
          </div>
          <p class="head-sub">Add a Minecraft Java, Bedrock, Hytale or SteamCMD server, or run a fully custom process.</p>
        </div>
      </div>
      {#if !denied && options}
        <div class="head-actions">
          <button class="icon-btn" onclick={() => load(true)} disabled={loading} aria-label="Refresh server options" title="Refresh options">
            <RefreshCw size={15} class={loading ? 'spin' : ''} />
          </button>
        </div>
      {/if}
    </header>

    {#if loading && !options}
      <div class="loading-state" role="status" aria-live="polite">
        <LoaderCircle size={18} class="spin" />
        <span>Loading server options…</span>
      </div>
    {:else if denied}
      <div class="center-state">
        <div class="state-icon"><ShieldAlert size={22} /></div>
        <h2>Server creation permission required</h2>
        <p>Your account needs Crafty's Create servers permission to add servers. Ask an administrator to grant it in Access.</p>
      </div>
    {:else if loadError && !options}
      <div class="center-state">
        <div class="state-icon error"><AlertTriangle size={22} /></div>
        <h2>Could not load server options</h2>
        <p>{loadError}</p>
        <button class="btn" onclick={() => load()}><RefreshCw size={13} /> Try again</button>
      </div>
    {:else if options}
      <form class="create-form" onsubmit={submit} novalidate>
        <section class="form-card">
          <div class="card-head">
            <div>
              <h2>Platform</h2>
              <p>Choose what kind of server to create and how its files are obtained.</p>
            </div>
          </div>
          <div class="platform-tabs" role="tablist" aria-label="Server platform">
            {#each platforms as p (p.id)}
              <button
                type="button"
                role="tab"
                class="platform-tab"
                class:active={platform === p.id}
                aria-selected={platform === p.id}
                onclick={() => selectPlatform(p.id)}
                disabled={submitting || uploadBusy}
              >
                {p.label}
              </button>
            {/each}
          </div>
          <div class="mode-tabs" role="group" aria-label="Creation mode">
            {#each currentModes as m (m)}
              <button
                type="button"
                class="mode-tab"
                class:active={mode === m}
                aria-pressed={mode === m}
                onclick={() => selectMode(m)}
                disabled={submitting || uploadBusy}
              >
                {m === 'download' ? (isSteam ? 'Download with SteamCMD' : 'Download') : m === 'import' ? 'Import archive' : m === 'raw' ? 'Raw command' : prettify(m)}
              </button>
            {/each}
          </div>
          <p class="mode-hint">
            {#if isJava && mode === 'download'}
              Downloads a cached Java server build from the configured catalogue and writes server.properties and eula.txt into a new server directory.
            {:else if isJava && mode === 'import'}
              Extracts an uploaded .zip archive containing an existing Minecraft Java server into a new server directory.
            {:else if isBedrock && mode === 'download'}
              Downloads the official Bedrock Dedicated Server files for this host.
            {:else if isBedrock && mode === 'import'}
              Extracts an uploaded Bedrock archive and configures the executable Crafty should launch.
            {:else if isHytale && mode === 'download'}
              Downloads the Hytale server installer and creates a new Hytale server with the configured memory limits.
            {:else if isHytale && mode === 'import'}
              Extracts an uploaded Hytale archive and configures the executable and memory limits.
            {:else if isSteam && mode === 'download'}
              Uses SteamCMD to install the selected Steam server application into the new server directory.
            {:else if isCustom && mode === 'raw'}
              Creates a server that runs any command in its own directory without a game-specific adapter.
            {:else if isCustom && mode === 'import'}
              Extracts an uploaded archive and launches your custom command inside it.
            {/if}
          </p>
        </section>

        <section class="form-card">
          <div class="card-head">
            <div>
              <h2>General</h2>
              <p>Name, lifecycle and monitoring settings for the new server.</p>
            </div>
          </div>
          <div class="form-grid">
            <label class="field span-2">
              <span>Name</span>
              <input type="text" name="name" maxlength="64" bind:value={name} placeholder="Survival" disabled={submitting} autocomplete="off" />
              <small>2-64 characters. Cannot contain /, \ or #.</small>
            </label>

            {#if !isCustom}
              <label class="field">
                <span>Monitoring host</span>
                <input type="text" name="host" bind:value={host} placeholder="127.0.0.1" disabled={submitting} autocomplete="off" spellcheck="false" />
              </label>
              <label class="field">
                <span>Port</span>
                <input type="number" name="port" bind:value={port} min="1" max="65535" step="1" placeholder="25565" disabled={submitting} />
                <small>1-65535. The game or status port used for monitoring.</small>
              </label>
            {:else}
              <div class="field span-2">
                <span class="readonly-note">Custom processes are managed without game status monitoring; no host or port is required.</span>
              </div>
            {/if}

            {#if showJavaBuilds}
              <label class="field">
                <span>Category</span>
                <select name="category" value={category} onchange={(e) => applyCategory((e.currentTarget as HTMLSelectElement).value)} disabled={submitting || categories.length === 0}>
                  {#each categories as cat (cat.id)}
                    <option value={cat.id}>{cat.label}</option>
                  {/each}
                </select>
              </label>
              <label class="field">
                <span>Server type</span>
                <select name="type" value={typeId} onchange={(e) => applyType((e.currentTarget as HTMLSelectElement).value)} disabled={submitting || !currentCategory || currentCategory.types.length === 0}>
                  {#each currentCategory?.types ?? [] as t (t.id)}
                    <option value={t.id}>{prettify(t.id)}</option>
                  {/each}
                </select>
              </label>
              <label class="field">
                <span>Version</span>
                <select name="version" bind:value={version} disabled={submitting || !currentType || currentType.versions.length === 0}>
                  {#each currentType?.versions ?? [] as v (v)}
                    <option value={v}>{v}</option>
                  {/each}
                </select>
              </label>
            {/if}

            {#if showMemory}
              <label class="field">
                <span>Minimum memory (GiB)</span>
                <input type="number" name="mem_min" bind:value={memMin} min="0.5" step="0.5" disabled={submitting} />
              </label>
              <label class="field">
                <span>Maximum memory (GiB)</span>
                <input type="number" name="mem_max" bind:value={memMax} min="0.5" step="0.5" disabled={submitting} />
              </label>
            {/if}

            {#if showSteamApp}
              <label class="field">
                <span>Steam App ID</span>
                <input type="text" name="app_id" inputmode="numeric" bind:value={steamAppId} placeholder="e.g. 380870" disabled={submitting} autocomplete="off" />
                <small>The numeric Steam application ID installed by SteamCMD.</small>
              </label>
            {/if}

            <label class="check-row span-2">
              <input type="checkbox" bind:checked={autostart} disabled={submitting} />
              <span><strong>Autostart</strong><small>Start this server automatically when Mallard's backend boots.</small></span>
            </label>
            <label class="field">
              <span>Autostart delay (seconds)</span>
              <input type="number" name="autostart_delay" bind:value={autostartDelay} min="0" step="1" disabled={submitting} />
            </label>
            <div class="field checkbox-field">
              <span>Crash detection</span>
              <label class="check-row compact">
                <input type="checkbox" bind:checked={crashDetection} disabled={submitting} />
                <span><strong>Detect crashes</strong><small>Mark the server as crashed if it exits unexpectedly.</small></span>
              </label>
            </div>
          </div>
        </section>

        {#if showJavaBuilds}
          <section class="form-card">
            <div class="card-head">
              <div>
                <h2>Java build</h2>
                <p>Choose a cached server software build. The catalogue is refreshed by the backend.</p>
              </div>
              {#if options.minecraft_java?.cache_last_refreshed}
                <span class="cache-meta">Cache refreshed {relativeTime(options.minecraft_java.cache_last_refreshed)}</span>
              {/if}
            </div>
            {#if javaCacheEmpty}
              <div class="empty-inline"><AlertTriangle size={15} /><span>No cached server builds are available. Upload/import a server archive or use the CLI/API after cache refresh.</span></div>
            {:else}
              <p class="mode-hint">
                Selected: <strong>{prettify(typeId)}</strong> {version} · {category || 'catalogue'} · {memMin}–{memMax} GiB · port {port}.
              </p>
            {/if}
          </section>
        {/if}

        {#if showArchive}
          <section class="form-card">
            <div class="card-head">
              <div>
                <h2>Server archive</h2>
                <p>Select an uploaded archive or upload a new .zip containing the server files.</p>
              </div>
            </div>

            {#if (options.imports ?? []).length === 0}
              <div class="empty-inline"><Archive size={15} /><span>No server archives uploaded yet. Upload a .zip archive below.</span></div>
            {:else}
              <div class="archive-list" role="radiogroup" aria-label="Server archive">
                {#each options.imports ?? [] as item (item.name)}
                  <label class="archive-option" class:selected={archiveName === item.name}>
                    <input type="radio" name="archive" value={item.name} bind:group={archiveName} disabled={submitting || uploadBusy} />
                    <span class="archive-main">
                      <strong>{item.name}</strong>
                      <small>{bytes(item.size_bytes)} · {item.modified_at ? relativeTime(item.modified_at) : 'unknown date'}</small>
                    </span>
                  </label>
                {/each}
              </div>
            {/if}

            <div class="upload-row">
              <label class="field upload-field">
                <span>Upload .zip archive</span>
                <input
                  bind:this={fileInputEl}
                  type="file"
                  name="archive_file"
                  accept=".zip,application/zip,application/x-zip-compressed"
                  onchange={onFileChange}
                  disabled={submitting || uploadBusy}
                />
              </label>
              <button type="button" class="btn upload-btn" onclick={uploadArchive} disabled={!selectedFile || uploadBusy || submitting}>
                {#if uploadBusy}<LoaderCircle size={13} class="spin" /> Uploading {uploadProgress}%{:else}<Upload size={13} /> Upload archive{/if}
              </button>
            </div>
            {#if uploadBusy}
              <div class="upload-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={uploadProgress}>
                <span style={`width: ${uploadProgress}%`}></span>
              </div>
            {/if}
            {#if uploadError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{uploadError}</span></div>{/if}
            {#if uploadMessage}<div class="upload-ok">{uploadMessage}</div>{/if}

            <div class="form-grid">
              <label class="field span-2">
                <span>Archive internal path</span>
                <input type="text" name="archive_internal_path" bind:value={archivePath} placeholder="server_files/my_server/" disabled={submitting || uploadBusy} autocomplete="off" spellcheck="false" />
                <small>Optional path inside the zip where the server files start; leave blank for the archive root.</small>
              </label>

              {#if showJarfile}
                <label class="field">
                  <span>JAR file</span>
                  <input type="text" name="jarfile" bind:value={jarfile} placeholder="server.jar" disabled={submitting || uploadBusy} autocomplete="off" spellcheck="false" />
                  <small>The JAR file relative to the internal path above.</small>
                </label>
              {/if}

              {#if showExecutable}
                <label class="field">
                  <span>Executable</span>
                  <input type="text" name="executable" bind:value={executable} placeholder={executablePlaceholder} disabled={submitting || uploadBusy} autocomplete="off" spellcheck="false" />
                  <small>The executable file Crafty should launch, relative to the extracted files.</small>
                </label>
              {/if}

              {#if isCustom || isBedrock || isHytale}
                <label class="field" class:span-2={!showExecutable}>
                  <span>{isCustom ? 'Command' : 'Command (optional)'}</span>
                  <input
                    type="text"
                    name="command"
                    class="mono"
                    bind:value={command}
                    placeholder={commandPlaceholder}
                    disabled={submitting || uploadBusy}
                    autocomplete="off"
                    spellcheck="false"
                  />
                  <small>{isCustom ? 'Required. The command Crafty runs to start this server.' : 'Optional override for the default launch command.'}</small>
                </label>
              {/if}
            </div>
          </section>
        {/if}

        {#if isCustom && mode === 'raw'}
          <section class="form-card">
            <div class="card-head">
              <div>
                <h2>Command</h2>
                <p>Custom processes run the command you specify inside the server directory.</p>
              </div>
            </div>
            <div class="form-grid">
              <label class="field span-2">
                <span>Command</span>
                <input
                  type="text"
                  name="command"
                  class="mono"
                  bind:value={command}
                  placeholder={commandPlaceholder}
                  disabled={submitting || uploadBusy}
                  autocomplete="off"
                  spellcheck="false"
                />
                <small>Required. For example <code>caddy start</code> or a script inside the server directory.</small>
              </label>
            </div>
          </section>
        {/if}

        {#if showEula}
          <section class="form-card">
            <div class="card-head">
              <div>
                <h2>License &amp; EULA</h2>
                <p>{isSteam ? 'SteamCMD downloads require accepting the server license terms.' : 'Confirm the Minecraft EULA before creating the server.'}</p>
              </div>
            </div>
            <label class="check-row eula-row">
              <input type="checkbox" name="agree_to_eula" bind:checked={agreeEula} disabled={submitting} />
              <span>
                <strong>
                  {#if isSteam}
                    I accept the SteamCMD/server license terms
                  {:else}
                    I accept the Minecraft EULA (<a href="https://aka.ms/MinecraftEULA" target="_blank" rel="noopener noreferrer">https://aka.ms/MinecraftEULA</a>)
                  {/if}
                </strong>
                <small>
                  {#if isSteam}
                    Required before a SteamCMD server can be installed.
                  {:else if isJava}
                    Optional now; if you leave it unchecked, eula.txt will contain eula=false.
                  {:else}
                    Required before a Bedrock or Hytale server can be created.
                  {/if}
                </small>
              </span>
            </label>
            {#if isJava && !agreeEula}
              <div class="warning-inline"><AlertTriangle size={14} /><span>The server will not start until EULA is accepted in eula.txt; you can accept it later via Files.</span></div>
            {/if}
          </section>
        {/if}

        {#if showRoles}
          <section class="form-card">
            <div class="card-head">
              <div>
                <h2>Roles</h2>
                <p>Optionally add existing roles to the new server with full permissions.</p>
              </div>
            </div>
            <div class="role-checks">
              {#each options.roles as role (role.id)}
                <label class="check-card">
                  <input type="checkbox" checked={selectedRoles.includes(role.id)} onchange={() => toggleRole(role.id)} disabled={submitting} />
                  <span><strong>{role.name}</strong><small>Role #{role.id}</small></span>
                </label>
              {/each}
            </div>
          </section>
        {/if}

        {#if formError}
          <div class="form-error" role="alert"><AlertTriangle size={14} /><span>{formError}</span></div>
        {/if}

        <div class="form-actions">
          <button type="button" class="btn" onclick={() => navigate('/mallard/servers')} disabled={submitting || uploadBusy}>Cancel</button>
          <button type="submit" class="btn btn-primary submit-create" disabled={submitDisabled}>
            {#if submitting}<LoaderCircle size={14} class="spin" /> Creating server…{:else}<Plus size={14} /> Create server{/if}
          </button>
        </div>
        <p class="creation-note">Creation may take time while Crafty downloads the server files.</p>
      </form>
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
  .loading-state { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 64px 0; color: var(--muted); font-size: 13px; }
  .center-state { min-height: 340px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 24px; gap: 7px; }
  .state-icon { width: 48px; height: 48px; display: inline-flex; align-items: center; justify-content: center; border-radius: 12px; border: 1px solid var(--border); background: var(--surface); color: var(--muted); margin-bottom: 6px; }
  .state-icon.error { color: var(--danger); background: var(--danger-soft); border-color: color-mix(in srgb, var(--danger) 35%, transparent); }
  .center-state h2 { margin: 0; font-size: 17px; font-weight: 630; letter-spacing: -0.02em; }
  .center-state p { margin: 0 0 8px; max-width: 460px; color: var(--muted); font-size: 13px; line-height: 1.55; }
  .create-form { display: grid; gap: 12px; }
  .form-card { display: grid; gap: 12px; padding: 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); min-width: 0; }
  .card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
  .card-head h2 { margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  .card-head p { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.45; }
  .cache-meta { color: var(--faint); font-size: 10.5px; white-space: nowrap; }
  .platform-tabs { display: flex; flex-wrap: wrap; gap: 6px; }
  .platform-tab { height: 30px; padding: 0 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); color: var(--muted); font-size: 12px; font-weight: 550; transition: background 120ms ease, border-color 120ms ease, color 120ms ease; }
  .platform-tab:hover:not(:disabled) { color: var(--text); border-color: var(--border-strong); }
  .platform-tab.active { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-bright); }
  .mode-tabs { display: inline-flex; flex-wrap: wrap; gap: 2px; padding: 2px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); justify-self: start; }
  .mode-tab { height: 26px; padding: 0 9px; border: none; border-radius: 5px; background: transparent; color: var(--muted); font-size: 11.5px; font-weight: 550; }
  .mode-tab:hover:not(:disabled) { color: var(--text); }
  .mode-tab.active { background: var(--surface); color: var(--accent-bright); box-shadow: 0 1px 2px rgba(0, 0, 0, 0.18); }
  .mode-hint { margin: 0; color: var(--muted); font-size: 11.5px; line-height: 1.5; }
  .mode-hint strong { color: var(--text-soft); font-weight: 600; }
  .form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px 12px; }
  .span-2 { grid-column: 1 / -1; }
  .field { display: grid; gap: 5px; min-width: 0; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field > input, .field > select { width: 100%; min-width: 0; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field > input[type='file'] { height: auto; padding: 5px 7px; font-size: 11.5px; }
  .field > input:focus, .field > select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field > input:disabled, .field > select:disabled { opacity: 0.6; }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .field code { font-family: var(--font-mono); font-size: 10.5px; color: var(--muted); background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 4px; padding: 1px 4px; }
  .readonly-note { color: var(--muted); font-size: 11.5px; font-weight: 450; line-height: 1.5; }
  .checkbox-field { align-content: start; }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { width: auto; height: auto; margin-top: 2px; accent-color: var(--accent); flex: none; }
  .check-row span { display: grid; gap: 1px; min-width: 0; }
  .check-row strong { font-weight: 570; }
  .check-row small { color: var(--faint); font-size: 10.5px; line-height: 1.4; }
  .check-row.compact { margin-top: 2px; }
  .check-row.compact strong { font-weight: 550; font-size: 11.5px; }
  .eula-row a { color: var(--accent-bright); text-decoration: underline; text-underline-offset: 2px; overflow-wrap: anywhere; }
  .empty-inline, .warning-inline { display: flex; align-items: flex-start; gap: 7px; padding: 9px 10px; border: 1px dashed var(--border-strong); border-radius: 7px; color: var(--muted); font-size: 11.5px; line-height: 1.5; }
  .empty-inline :global(svg), .warning-inline :global(svg) { flex: none; margin-top: 1px; }
  .warning-inline { border-style: solid; border-color: color-mix(in srgb, var(--warn) 35%, transparent); background: var(--warn-soft); color: var(--warn); }
  .archive-list { display: grid; gap: 6px; max-height: 220px; overflow-y: auto; }
  .archive-option { display: flex; align-items: flex-start; gap: 8px; padding: 8px 9px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg-elevated); cursor: pointer; }
  .archive-option.selected { border-color: var(--accent-border); background: var(--surface); box-shadow: 0 0 0 2px var(--accent-soft); }
  .archive-option input { width: auto; height: auto; margin-top: 2px; accent-color: var(--accent); flex: none; }
  .archive-main { display: grid; gap: 1px; min-width: 0; }
  .archive-main strong { font-size: 12px; font-weight: 570; color: var(--text-soft); overflow-wrap: anywhere; }
  .archive-main small { color: var(--faint); font-size: 10.5px; }
  .upload-row { display: flex; align-items: flex-end; gap: 8px; flex-wrap: wrap; }
  .upload-field { flex: 1; min-width: 200px; }
  .upload-btn { height: 34px; }
  .upload-progress { height: 5px; border-radius: 999px; background: var(--surface-active); overflow: hidden; }
  .upload-progress span { display: block; height: 100%; background: var(--accent); transition: width 120ms ease; }
  .upload-ok { color: var(--accent-bright); font-size: 11.5px; font-weight: 550; }
  .form-error { display: flex; align-items: flex-start; gap: 7px; padding: 9px 10px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 7px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.45; }
  .form-error :global(svg) { flex: none; margin-top: 1px; }
  .role-checks { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
  .check-card { display: flex; align-items: flex-start; gap: 7px; padding: 7px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); cursor: pointer; }
  .check-card input { width: auto; height: auto; margin-top: 2px; accent-color: var(--accent); }
  .check-card span { display: grid; gap: 1px; min-width: 0; }
  .check-card strong { font-size: 11.5px; font-weight: 560; color: var(--text-soft); overflow-wrap: anywhere; }
  .check-card small { font-size: 10px; color: var(--faint); }
  .form-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 8px; padding-top: 2px; }
  .submit-create { min-width: 132px; }
  .creation-note { margin: -2px 0 0; text-align: right; color: var(--faint); font-size: 10.5px; }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .form-grid { grid-template-columns: 1fr; }
    .role-checks { grid-template-columns: 1fr; }
    .card-head { flex-direction: column; gap: 4px; }
    .cache-meta { white-space: normal; }
    .upload-row { flex-direction: column; align-items: stretch; }
    .upload-field { min-width: 0; }
    .form-actions { flex-direction: column-reverse; }
    .form-actions .btn { width: 100%; }
    .creation-note { text-align: left; }
  }
</style>
