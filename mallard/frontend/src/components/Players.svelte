<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    Ban,
    CircleOff,
    Clock3,
    History,
    Info,
    LoaderCircle,
    LockKeyhole,
    RefreshCw,
    Shield,
    ShieldOff,
    UserMinus,
    UserRound,
    Users
  } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import type { PlanData, PlayerProfile, PlayersData, ServerRow } from '../lib/types';
  import { formatDateTime, formatTime, initials, relativeTime } from '../lib/format';

  type WhitelistEntry = {
    name: string;
    uuid?: string | null;
  };

  type IpBanEntry = {
    ip: string;
    reason?: string | null;
    source?: string | null;
    created?: string | null;
    expires?: string | null;
  };

  type PlayersDataExt = PlayersData & {
    whitelist?: WhitelistEntry[];
    ip_bans?: IpBanEntry[];
    whitelist_enabled?: boolean | null;
  };

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let data = $state<PlayersDataExt | null>(null);
  let loading = $state(true);
  let error = $state('');
  let busy = $state<string | null>(null);
  let pollTimer: number | null = null;
  let selectedName = $state<string | null>(null);
  let brokenAvatars = $state<Record<string, boolean>>({});
  let plan = $state<PlanData | null>(null);
  let planError = $state('');
  let planTimer: number | null = null;
  let whitelistName = $state('');
  let ipToBan = $state('');
  let ipReason = $state('');

  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const perms = $derived(data?.permissions ?? server?.permissions ?? null);
  const running = $derived(Boolean(data?.stats.running));
  const canModerate = $derived(Boolean(perms?.players && perms?.commands && running));
  const profiles = $derived<PlayerProfile[]>(data?.profiles ?? []);
  const selectedProfile = $derived.by(() => {
    if (!profiles.length) return null;
    return profiles.find((p) => p.name === selectedName) ?? profiles[0];
  });
  const totalRecordedSeconds = $derived(profiles.reduce((sum, p) => sum + Number(p.playtime_seconds || 0), 0));
  const whitelist = $derived(data?.whitelist ?? []);
  const ipBans = $derived(data?.ip_bans ?? []);
  const whitelistEnabled = $derived(data?.whitelist_enabled ?? null);
  const whitelistStatusLabel = $derived(whitelistEnabled === true ? 'Enabled' : whitelistEnabled === false ? 'Disabled' : 'Unknown');

  function formatDuration(seconds: number | null | undefined): string {
    if (seconds === null || seconds === undefined) return '—';
    const s = Math.max(0, Math.round(Number(seconds)));
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m}m ${s % 60}s`;
    const h = Math.floor(m / 60);
    const remM = m % 60;
    if (h < 24) return `${h}h ${remM}m`;
    return `${Math.floor(h / 24)}d ${h % 24}h ${remM}m`;
  }

  function avatarBroken(name: string): boolean {
    return Boolean(brokenAvatars[name]);
  }

  function markAvatarBroken(name: string) {
    brokenAvatars = { ...brokenAvatars, [name]: true };
  }

  function activityLevel(seconds: number): string {
    if (!seconds) return 'lvl0';
    if (seconds < 600) return 'lvl1';
    if (seconds < 1800) return 'lvl2';
    if (seconds < 3600) return 'lvl3';
    return 'lvl4';
  }

  function selectProfile(name: string) {
    selectedName = name;
  }

  $effect(() => {
    if (profiles.length && (!selectedName || !profiles.some((p) => p.name === selectedName))) {
      selectedName = (profiles.find((p) => p.online) ?? profiles[0]).name;
    }
  });

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<PlayersDataExt>(`/servers/${serverId}/players`);
      error = '';
    } catch (err) {
      if (!data) error = err instanceof Error ? err.message : 'Could not load players';
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    serverId;
    data = null;
    plan = null;
    planError = '';
    load();
    loadPlan();
  });

  async function loadPlan(silent = false) {
    try {
      plan = await api<PlanData>(`/servers/${serverId}/plan`);
      planError = '';
    } catch (err) {
      if (!silent) planError = err instanceof Error ? err.message : 'Could not load Plan analytics';
    }
  }

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) setTimeout(() => load(true), 900);
  }

  onMount(() => {
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, 7000);
    planTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') loadPlan(true);
    }, 20000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
      if (planTimer) window.clearInterval(planTimer);
      window.removeEventListener('mallard-server-changed', onServerChanged);
    };
  });

  function afterAction() {
    window.setTimeout(() => load(true), 900);
    window.setTimeout(() => {
      load(true);
      onRefresh();
      window.dispatchEvent(new CustomEvent('mallard-server-changed', { detail: serverId }));
    }, 2800);
    window.setTimeout(() => {
      load(true);
      onRefresh();
    }, 6500);
  }

  function isOp(name: string) {
    return (data?.ops ?? []).some((n) => n.toLowerCase() === name.toLowerCase());
  }

  async function sendAction(action: string, player: string, reason = '') {
    busy = `${action}:${player}`;
    try {
      await api(`/servers/${serverId}/players/action`, {
        method: 'POST',
        body: JSON.stringify({ action, player, reason })
      });
      toast(`${action[0].toUpperCase() + action.slice(1)} queued for ${player}`, 'success');
      afterAction();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Action failed', 'error');
    } finally {
      busy = null;
    }
  }

  async function sendExtraAction(
    action: string,
    payload: Record<string, unknown>,
    busyKey: string,
    successText: string
  ): Promise<boolean> {
    if (busy) return false;
    busy = busyKey;
    try {
      await api(`/servers/${serverId}/players/action`, {
        method: 'POST',
        body: JSON.stringify({ action, ...payload })
      });
      toast(successText, 'success');
      afterAction();
      window.setTimeout(() => load(true), 700);
      return true;
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Action failed', 'error');
      return false;
    } finally {
      busy = null;
    }
  }

  async function addWhitelist(e?: SubmitEvent) {
    e?.preventDefault();
    if (!canModerate || busy) return;
    const name = whitelistName.trim();
    if (!/^[A-Za-z0-9_]{1,16}$/.test(name)) {
      toast('Enter a player name (1–16 letters, digits or underscores)', 'error');
      return;
    }
    const ok = await sendExtraAction('whitelist_add', { player: name }, `whitelist_add:${name}`, `Added ${name} to the whitelist`);
    if (ok) whitelistName = '';
  }

  function removeWhitelist(entry: WhitelistEntry) {
    if (!canModerate || busy) return;
    requestConfirm({
      title: `Remove ${entry.name} from the whitelist?`,
      body: 'The player is removed from whitelist.json through the vanilla whitelist remove command. They will not be able to join while the whitelist is enabled.',
      target: displayName,
      detail: `Whitelist · ${entry.name}`,
      confirmLabel: 'Remove from whitelist',
      onConfirm: async () => {
        await sendExtraAction('whitelist_remove', { player: entry.name }, `whitelist_remove:${entry.name}`, `Removed ${entry.name} from the whitelist`);
      }
    });
  }

  function setWhitelistEnabled(enabled: boolean) {
    if (!canModerate || busy) return;
    const action = enabled ? 'whitelist_on' : 'whitelist_off';
    void sendExtraAction(action, {}, `whitelist:${action}`, enabled ? 'Whitelist enabled' : 'Whitelist disabled');
  }

  function reloadWhitelist() {
    if (!canModerate || busy) return;
    void sendExtraAction('whitelist_reload', {}, 'whitelist:reload', 'Whitelist reloaded');
  }

  function banIp(e?: SubmitEvent) {
    e?.preventDefault();
    if (!canModerate || busy) return;
    const ip = ipToBan.trim();
    if (!ip) {
      toast('Enter an IP address to ban', 'error');
      return;
    }
    const reason = ipReason.trim();
    requestConfirm({
      title: `Ban IP ${ip}?`,
      body: 'The address is added to banned-ips.json through the vanilla ban-ip command. New connections from this address will be rejected.',
      target: displayName,
      detail: `IP ban · ${ip}${reason ? ` · Reason: ${reason}` : ''}`,
      confirmLabel: 'Ban IP',
      tone: 'danger',
      onConfirm: async () => {
        const ok = await sendExtraAction('ban_ip', { ip, reason }, `ban_ip:${ip}`, `IP ${ip} banned`);
        if (ok) {
          ipToBan = '';
          ipReason = '';
        }
      }
    });
  }

  function pardonIp(entry: IpBanEntry) {
    if (!canModerate || busy) return;
    requestConfirm({
      title: `Pardon IP ${entry.ip}?`,
      body: 'The address is removed from banned-ips.json through the vanilla pardon command.',
      target: displayName,
      detail: `Banned IP · ${entry.ip}${entry.reason ? ` · ${entry.reason}` : ''}`,
      confirmLabel: 'Pardon IP',
      onConfirm: async () => {
        await sendExtraAction('pardon_ip', { ip: entry.ip }, `pardon_ip:${entry.ip}`, `IP ${entry.ip} unbanned`);
      }
    });
  }

  function moderate(action: 'kick' | 'ban' | 'op' | 'deop', player: string) {
    if (!canModerate || busy) return;
    if (action === 'kick' || action === 'ban') {
      const isBan = action === 'ban';
      requestConfirm({
        title: `${isBan ? 'Ban' : 'Kick'} ${player}?`,
        body: isBan
          ? 'The player will be removed and added to banned-players.json. They can be unbanned from this page.'
          : 'The player will be disconnected from the server. They can reconnect unless banned.',
        target: displayName,
        detail: `Online player · ${player}`,
        confirmLabel: isBan ? 'Ban player' : 'Kick player',
        tone: 'danger',
        input: { label: 'Reason (optional)', placeholder: isBan ? 'Shown in the ban list' : 'Shared with the command log', value: '' },
        onConfirm: async (reason) => {
          await sendAction(action, player, reason ?? '');
        }
      });
    } else {
      const promoting = action === 'op';
      requestConfirm({
        title: `${promoting ? 'Grant operator to' : 'Remove operator from'} ${player}?`,
        body: promoting
          ? 'The player receives operator level 4 on this server through the vanilla ops list.'
          : 'Operator level is removed from this player in ops.json.',
        target: displayName,
        detail: `Online player · ${player}`,
        confirmLabel: promoting ? 'Grant operator' : 'Remove operator',
        tone: promoting ? 'danger' : 'default',
        onConfirm: async () => {
          await sendAction(action, player);
        }
      });
    }
  }

  function unban(player: string) {
    if (!canModerate || busy) return;
    requestConfirm({
      title: `Unban ${player}?`,
      body: 'The player is removed from banned-players.json with the vanilla pardon command.',
      target: displayName,
      detail: `Banned player · ${player}`,
      confirmLabel: 'Unban player',
      onConfirm: async () => {
        await sendAction('pardon', player);
      }
    });
  }

  function formatCreated(raw: string | null): string {
    if (!raw) return 'Unknown';
    const m = raw.match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})/);
    if (m) return `${m[1]} ${m[2]}`;
    return raw;
  }
</script>

<svelte:head><title>{displayName} · Players · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Players</h1>
          <span class="pill">{displayName}</span>
          <span class="pill" class:pill-ok={running} class:pill-warn={!running}>{running ? 'Online' : 'Offline'}</span>
        </div>
        <p class="head-sub">
          Online names come from the live Crafty ping sample; bans from banned-players.json; operators from ops.json.
          {#if data?.stats.sampled_at}<span class="dot-sep">·</span> sample {relativeTime(data.stats.sampled_at)}{/if}
        </p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh players" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
      </div>
    </header>

    {#if error && !data}
      <div class="state"><AlertTriangle size={20} /><h2>Could not load players</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading players…</div>
    {:else if data}
      <section class="metrics" aria-label="Player summary">
        <div class="metric">
          <span class="label"><Users size={12} /> Online now</span>
          <span class="value tabular">{running ? `${data.stats.online} / ${data.stats.max}` : '—'}</span>
          <span class="sub">{running ? (data.stats.stale ? 'Ping sample stale' : 'Live ping sample') : 'Server offline'}</span>
        </div>
        <div class="metric">
          <span class="label"><Shield size={12} /> Operators</span>
          <span class="value tabular">{perms?.players ? data.ops.length : '—'}</span>
          <span class="sub">{perms?.players ? 'From ops.json' : 'Needs Players permission'}</span>
        </div>
        <div class="metric">
          <span class="label"><Ban size={12} /> Banned players</span>
          <span class="value tabular">{perms?.players ? data.banned.length : '—'}</span>
          <span class="sub">{perms?.players ? 'From banned-players.json' : 'Needs Players permission'}</span>
        </div>
        <div class="metric">
          <span class="label"><Clock3 size={12} /> Recorded playtime</span>
          <span class="value tabular">{profiles.length ? formatDuration(totalRecordedSeconds) : 'None yet'}</span>
          <span class="sub">{profiles.length} tracked profile{profiles.length === 1 ? '' : 's'} · from server log sessions</span>
        </div>
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Users size={15} /> Online players</h2>
            <p class="sub">Names and count from Crafty's latest ping sample · player UUIDs are not included in that sample</p>
          </div>
          {#if perms && !(perms.players && perms.commands)}
            <span class="pill pill-warn"><LockKeyhole size={12} /> Moderation needs Players + Commands</span>
          {/if}
        </div>
        {#if !running}
          <div class="empty">
            <CircleOff size={18} />
            <div><strong>Server is offline</strong><p>No player list is available while the server is stopped. Start it from Overview to see real players here.</p></div>
          </div>
        {:else if data.online.length === 0}
          <div class="empty">
            <UserRound size={18} />
            <div><strong>No players online</strong><p>The latest live ping reported zero players. Names will appear here as soon as someone joins; no demo names are invented.</p></div>
          </div>
        {:else}
          <ul class="player-list">
            {#each data.online as player (player.name)}
              {@const op = isOp(player.name)}
              {@const prof = profiles.find((p) => p.name === player.name)}
              <li class="player-item" class:selected={selectedProfile?.name === player.name}>
                <span class="player-avatar">
                  {#if !avatarBroken(player.name)}
                    <img src={`https://mc-heads.net/avatar/${encodeURIComponent(player.name)}/64`} alt="" loading="lazy" referrerpolicy="no-referrer" onerror={() => markAvatarBroken(player.name)} />
                  {:else}{initials(player.name)}{/if}
                </span>
                <span class="player-main">
                  <span class="player-name">{player.name}</span>
                  <span class="player-meta">
                    <span class="online-pill"><span class="dot"></span> Online</span>
                    {#if op}<span class="op-pill"><Shield size={10} /> Operator</span>{/if}
                    {#if player.id}<span class="mono">{player.id}</span>{/if}
                    <span class="session-meta">
                      {#if prof?.current_session_start}
                        Session {formatDuration(prof.current_session_seconds)} · started {formatTime(prof.current_session_start)}
                      {:else}
                        Session start not recorded
                      {/if}
                    </span>
                    {#if prof}<span class="session-meta">· Recorded {formatDuration(prof.playtime_seconds)}</span>{/if}
                    {#if prof?.ping_ms !== null && prof?.ping_ms !== undefined}<span class="session-meta">· {prof.ping_ms} ms</span>{/if}
                  </span>
                </span>
                <span class="player-actions">
                  <button class="btn small" onclick={() => selectProfile(player.name)} title="Open player profile"><UserRound size={12} /> Profile</button>
                  {#if canModerate}
                    {#if op}
                      <button class="btn small" onclick={() => moderate('deop', player.name)} disabled={busy !== null} title="Remove operator"><ShieldOff size={12} /> Deop</button>
                    {:else}
                      <button class="btn small" onclick={() => moderate('op', player.name)} disabled={busy !== null} title="Grant operator"><Shield size={12} /> Op</button>
                    {/if}
                    <button class="btn small" onclick={() => moderate('kick', player.name)} disabled={busy !== null}><UserMinus size={12} /> Kick</button>
                    <button class="btn small btn-danger" onclick={() => moderate('ban', player.name)} disabled={busy !== null}><Ban size={12} /> Ban</button>
                  {:else}
                    <span class="action-locked"><LockKeyhole size={12} /> Actions require online server, Players and Commands permissions</span>
                  {/if}
                </span>
              </li>
            {/each}
          </ul>
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><History size={15} /> Player profiles &amp; session history <span class="count-pill">{profiles.length}</span></h2>
            <p class="sub">Sessions are recorded from real server log join/leave lines (retention {data.tracking?.retention_days ?? 30} days). Playtime and the 30-day activity calendar only include observed sessions since tracking began; nothing before that is invented. Ping is not reported by Crafty's server ping sample.</p>
          </div>
        </div>
        {#if profiles.length === 0}
          <div class="empty">
            <UserRound size={18} />
            <div><strong>No player profiles tracked yet</strong><p>Join the server with a real player once so Paper writes a join line; Mallard then records that session, playtime and activity. Offline names from Crafty's players cache appear here after they have been seen.</p></div>
          </div>
        {:else}
          <div class="profiles-layout">
            <div class="profile-list" role="list" aria-label="Tracked players">
              {#each profiles as prof (prof.name)}
                <button class="profile-row" class:active={selectedProfile?.name === prof.name} onclick={() => selectProfile(prof.name)} role="listitem">
                  <span class="player-avatar">
                    {#if !avatarBroken(prof.name)}
                      <img src={`https://mc-heads.net/avatar/${encodeURIComponent(prof.name)}/64`} alt="" loading="lazy" referrerpolicy="no-referrer" onerror={() => markAvatarBroken(prof.name)} />
                    {:else}{initials(prof.name)}{/if}
                  </span>
                  <span class="profile-row-main">
                    <strong>{prof.name}</strong>
                    <small>
                      {#if prof.online}<span class="online-pill"><span class="dot"></span> Online</span>{:else}Offline{/if}
                      {#if prof.op} · Operator{/if}
                      {#if prof.banned} · Banned{/if}
                      · {formatDuration(prof.playtime_seconds)} recorded
                    </small>
                  </span>
                </button>
              {/each}
            </div>
            {#if selectedProfile}
              <div class="profile-detail">
                <div class="profile-head">
                  <span class="player-avatar big">
                    {#if !avatarBroken(selectedProfile.name)}
                      <img src={`https://mc-heads.net/avatar/${encodeURIComponent(selectedProfile.name)}/96`} alt="" loading="lazy" referrerpolicy="no-referrer" onerror={() => markAvatarBroken(selectedProfile.name)} />
                    {:else}{initials(selectedProfile.name)}{/if}
                  </span>
                  <div>
                    <div class="profile-name-line">
                      <strong>{selectedProfile.name}</strong>
                      {#if selectedProfile.online}<span class="online-pill"><span class="dot"></span> Online</span>{:else}<span class="pill">Offline</span>{/if}
                      {#if selectedProfile.op}<span class="op-pill"><Shield size={10} /> Operator</span>{/if}
                      {#if selectedProfile.banned}<span class="pill pill-danger"><Ban size={10} /> Banned</span>{/if}
                    </div>
                    <small>{selectedProfile.online ? 'Currently connected' : selectedProfile.last_seen ? `Last seen ${relativeTime(selectedProfile.last_seen)}` : 'No session recorded yet'}</small>
                  </div>
                </div>
                <dl class="profile-facts">
                  <div><dt>Recorded playtime</dt><dd class="tabular">{formatDuration(selectedProfile.playtime_seconds)}</dd></div>
                  <div>
                    <dt>Current session</dt>
                    <dd>
                      {#if selectedProfile.online && selectedProfile.current_session_start}
                        {formatDuration(selectedProfile.current_session_seconds)} · joined {formatDateTime(selectedProfile.current_session_start)}
                      {:else if selectedProfile.online}
                        Start not recorded (joined before logs were captured)
                      {:else}
                        Not connected
                      {/if}
                    </dd>
                  </div>
                  <div><dt>Last seen</dt><dd>{selectedProfile.last_seen ? formatDateTime(selectedProfile.last_seen) : selectedProfile.cache_last_seen || 'Not recorded'}</dd></div>
                  <div><dt>First session tracked</dt><dd>{selectedProfile.first_seen ? formatDateTime(selectedProfile.first_seen) : 'None yet'}</dd></div>
                  <div><dt>Sessions recorded</dt><dd class="tabular">{selectedProfile.session_count}</dd></div>
                  <div>
                    <dt>Ping</dt>
                    {#if selectedProfile.ping_ms !== null && selectedProfile.ping_ms !== undefined}
                      <dd class="tabular">{selectedProfile.ping_ms} ms <span class="muted-dd">· Paper telemetry</span></dd>
                    {:else}
                      <dd class="muted-dd">Not reported by Crafty's ping sample</dd>
                    {/if}
                  </div>
                </dl>
                <div class="activity-block">
                  <div class="activity-head">
                    <strong>30-day activity</strong>
                    <span class="activity-legend"><span class="heat lvl0"></span><span class="heat lvl1"></span><span class="heat lvl2"></span><span class="heat lvl3"></span><span class="heat lvl4"></span> playtime per day</span>
                  </div>
                  <div class="heatmap" role="img" aria-label={`30-day playtime activity for ${selectedProfile.name}`}>
                    {#each selectedProfile.activity as day (day.date)}
                      <span class={`heat ${activityLevel(day.seconds)}`} title={`${day.date}: ${formatDuration(day.seconds)}`} aria-label={`${day.date}: ${formatDuration(day.seconds)}`}></span>
                    {/each}
                  </div>
                  <small class="activity-range">{selectedProfile.activity[0]?.date} → {selectedProfile.activity[selectedProfile.activity.length - 1]?.date}</small>
                </div>
                <div class="session-block">
                  <strong>Recent sessions</strong>
                  {#if selectedProfile.sessions.length === 0}
                    <p class="profile-empty">No sessions recorded yet. Join the server as this player to record the first real session from Paper's log.</p>
                  {:else}
                    <div class="session-list scroll-thin">
                      {#each selectedProfile.sessions as session (session.joined_ts)}
                        <div class="session-row">
                          <span class="session-dot" class:live={session.active}></span>
                          <span class="session-times">
                            <strong>{session.joined ? formatDateTime(session.joined) : 'Unknown join'}</strong>
                            <small>
                              {#if session.active}Active now{:else if session.left}Left {formatDateTime(session.left)}{:else}End time unknown{/if}
                              {#if session.source === 'inferred'} · end inferred when server stopped{/if}
                            </small>
                          </span>
                          <span class="session-duration tabular">{formatDuration(session.duration_seconds)}</span>
                        </div>
                      {/each}
                    </div>
                  {/if}
                </div>
              </div>
            {/if}
          </div>
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><History size={15} /> Plan player analytics</h2>
            <p class="sub">Optional Plan (Player Analytics) integration: real player playtime, sessions, last seen, registration, geolocation and recent session history served by Plan's local API through the Mallard backend. No Plan credential or dashboard login is exposed to the browser.</p>
          </div>
          {#if plan}
            <span class="pill" class:pill-ok={plan.available} class:pill-warn={!plan.available}>{plan.available ? 'Plan connected' : plan.detected ? 'Detected · unavailable' : 'Not detected'}</span>
          {/if}
        </div>
        {#if planError && !plan}
          <div class="empty compact"><AlertTriangle size={16} /><div><strong>Could not query Plan analytics</strong><p>{planError}</p></div></div>
        {:else if !plan}
          <div class="loading"><LoaderCircle size={16} class="spin" /> Checking Plan analytics…</div>
        {:else if !plan.available}
          <div class="empty compact">
            <Info size={16} />
            <div>
              <strong>Plan analytics unavailable</strong>
              <p>{plan.reason}. Player profiles and moderation above remain available; install/configure Plan's plugin webserver (or set MALLARD_PLAN_URL for a loopback URL) to connect it. Missing Plan data is marked unavailable, never invented.</p>
            </div>
          </div>
        {:else}
          <p class="plan-note"><Info size={12} /> {plan.reason}{#if plan.source_url} · {plan.source_url}{/if}</p>
          <div class="plan-grid">
            <div>
              <h3>Players · Plan historical statistics</h3>
              {#if plan.players.length === 0}
                <div class="empty compact"><Info size={15} /><div><p>Plan API responded but has not recorded any players yet. Join the server once so Plan stores a session, then refresh.</p></div></div>
              {:else}
                <div class="table-wrap scroll-thin">
                  <table class="ban-table plan-table">
                    <thead><tr><th>Player</th><th>Playtime</th><th>Sessions</th><th>Last seen</th><th>Registered</th><th>Activity</th></tr></thead>
                    <tbody>
                      {#each plan.players.slice(0, 30) as pl (pl.name)}
                        <tr>
                          <td class="banned-name"><span class="player-avatar tiny">{initials(pl.name)}</span><strong>{pl.name}</strong></td>
                          <td class="tabular">{formatDuration(pl.playtime_seconds)}</td>
                          <td class="tabular">{pl.sessions ?? '—'}</td>
                          <td class="date">{pl.last_seen ? formatDateTime(pl.last_seen) : '—'}</td>
                          <td class="date">{pl.registered_at ? formatDateTime(pl.registered_at) : '—'}</td>
                          <td class="date">{pl.activity_index || '—'}{#if pl.geolocation} · {pl.geolocation}{/if}</td>
                        </tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              {/if}
            </div>
            <div>
              <h3>Recent Plan sessions</h3>
              {#if plan.sessions.length === 0}
                <div class="empty compact"><Info size={15} /><div><p>No Plan sessions recorded yet. Sessions appear here after a player joins and Plan saves the session.</p></div></div>
              {:else}
                <div class="table-wrap scroll-thin">
                  <table class="ban-table plan-table">
                    <thead><tr><th>Player</th><th>Start</th><th>Duration</th><th>World</th><th>Deaths</th></tr></thead>
                    <tbody>
                      {#each plan.sessions.slice(0, 20) as sess (sess.start + sess.player)}
                        <tr>
                          <td><strong>{sess.player}</strong><span class="source">{sess.server_name}</span></td>
                          <td class="date">{sess.start ? formatDateTime(sess.start) : '—'}</td>
                          <td class="tabular">{formatDuration(sess.duration_seconds)}</td>
                          <td class="date">{sess.world || '—'}</td>
                          <td class="tabular">{sess.deaths}</td>
                        </tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Ban size={15} /> Banned players</h2>
            <p class="sub">Read from the server's banned-players.json</p>
          </div>
        </div>
        {#if !perms?.players}
          <div class="empty">
            <LockKeyhole size={18} />
            <div><strong>Banned list is restricted</strong><p>Your role does not have the Players permission on this server, so the ban list and moderation actions are not exposed.</p></div>
          </div>
        {:else if data.banned.length === 0}
          <div class="empty">
            <Ban size={18} />
            <div><strong>No banned players</strong><p>No entries are recorded in banned-players.json.</p></div>
          </div>
        {:else}
          <div class="table-wrap scroll-thin">
            <table class="ban-table">
              <thead><tr><th>Player</th><th>Reason</th><th>Banned</th><th class="right">Action</th></tr></thead>
              <tbody>
                {#each data.banned as entry (entry.name)}
                  <tr>
                    <td>
                      <div class="banned-name"><span class="player-avatar tiny">{initials(entry.name)}</span> <strong>{entry.name}</strong></div>
                    </td>
                    <td class="reason">{entry.reason || 'No reason recorded'}</td>
                    <td class="date">{formatCreated(entry.created)}{#if entry.source}<span class="source">by {entry.source}</span>{/if}</td>
                    <td class="right">
                      <button class="btn small btn-danger" onclick={() => unban(entry.name)} disabled={!canModerate || busy !== null} title={!running ? 'Start the server to unban players' : 'Unban player'}>
                        <History size={12} /> Unban
                      </button>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          {#if !running}<p class="note"><AlertTriangle size={12} /> Unban requires the server to be online so Crafty can send the pardon command.</p>{/if}
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Shield size={15} /> Whitelist <span class="count-pill">{whitelist.length}</span></h2>
            <p class="sub">Read from the server's whitelist.json; changes use vanilla whitelist commands through Crafty's console path.</p>
          </div>
          <span class="pill" class:pill-ok={whitelistEnabled === true} class:pill-warn={whitelistEnabled === false}>{whitelistStatusLabel}</span>
        </div>
        {#if !perms?.players}
          <div class="empty">
            <LockKeyhole size={18} />
            <div><strong>Whitelist is restricted</strong><p>Your role does not have the Players permission on this server, so whitelist entries and controls are not exposed.</p></div>
          </div>
        {:else}
          <div class="entry-toolbar">
            <div class="entry-toolbar-actions">
              <button class="btn small" onclick={() => setWhitelistEnabled(true)} disabled={!canModerate || busy !== null || whitelistEnabled === true} title={!canModerate ? 'Requires online server, Players and Commands permissions' : whitelistEnabled === true ? 'Whitelist is already enabled' : 'Enable whitelist'}><Shield size={12} /> Enable whitelist</button>
              <button class="btn small" onclick={() => setWhitelistEnabled(false)} disabled={!canModerate || busy !== null || whitelistEnabled === false} title={!canModerate ? 'Requires online server, Players and Commands permissions' : whitelistEnabled === false ? 'Whitelist is already disabled' : 'Disable whitelist'}><ShieldOff size={12} /> Disable whitelist</button>
              <button class="btn small" onclick={reloadWhitelist} disabled={!canModerate || busy !== null} title={!canModerate ? 'Requires online server, Players and Commands permissions' : 'Reload whitelist from disk'}><RefreshCw size={12} /> Reload whitelist</button>
            </div>
            <form class="inline-form" onsubmit={addWhitelist}>
              <input type="text" bind:value={whitelistName} placeholder="Player name" maxlength="16" disabled={!canModerate || busy !== null} aria-label="Whitelist player name" autocomplete="off" spellcheck="false" />
              <button type="submit" class="btn small btn-primary" disabled={!canModerate || busy !== null || !whitelistName.trim()}>Add player</button>
            </form>
          </div>
          {#if !canModerate}
            <p class="note"><LockKeyhole size={12} /> Requires online server, Players and Commands permissions for whitelist changes.</p>
          {/if}
          {#if whitelist.length === 0}
            <div class="empty">
              <Shield size={18} />
              <div><strong>No whitelisted players</strong><p>whitelist.json has no entries. Add a player above; no names are invented.</p></div>
            </div>
          {:else}
            <ul class="entry-list">
              {#each whitelist as entry (entry.name)}
                <li class="entry-row">
                  <span class="player-avatar tiny">{initials(entry.name)}</span>
                  <span class="entry-main">
                    <strong>{entry.name}</strong>
                    {#if entry.uuid}<span class="mono entry-uuid">{entry.uuid}</span>{/if}
                  </span>
                  <button class="btn small btn-danger" onclick={() => removeWhitelist(entry)} disabled={!canModerate || busy !== null} title={!canModerate ? 'Requires online server, Players and Commands permissions' : 'Remove from whitelist'}><UserMinus size={12} /> Remove</button>
                </li>
              {/each}
            </ul>
          {/if}
        {/if}
      </section>

      <section class="section">
        <div class="section-head">
          <div>
            <h2><Ban size={15} /> IP bans <span class="count-pill">{ipBans.length}</span></h2>
            <p class="sub">Read from the server's banned-ips.json; changes use vanilla ban-ip and pardon commands through Crafty's console path.</p>
          </div>
        </div>
        {#if !perms?.players}
          <div class="empty">
            <LockKeyhole size={18} />
            <div><strong>IP ban list is restricted</strong><p>Your role does not have the Players permission on this server, so banned-ips.json entries and controls are not exposed.</p></div>
          </div>
        {:else}
          <form class="ip-form" onsubmit={banIp}>
            <input type="text" class="mono" bind:value={ipToBan} placeholder="IP address" disabled={!canModerate || busy !== null} aria-label="IP address to ban" autocomplete="off" spellcheck="false" />
            <input type="text" bind:value={ipReason} placeholder="Reason (optional)" maxlength="256" disabled={!canModerate || busy !== null} aria-label="IP ban reason" />
            <button type="submit" class="btn small btn-danger" disabled={!canModerate || busy !== null || !ipToBan.trim()}><Ban size={12} /> Ban IP</button>
          </form>
          {#if !canModerate}
            <p class="note"><LockKeyhole size={12} /> Requires online server, Players and Commands permissions for IP ban changes.</p>
          {/if}
          {#if ipBans.length === 0}
            <div class="empty">
              <Ban size={18} />
              <div><strong>No IP bans</strong><p>No entries are recorded in banned-ips.json.</p></div>
            </div>
          {:else}
            <div class="table-wrap scroll-thin">
              <table class="ban-table">
                <thead><tr><th>IP address</th><th>Reason</th><th>Banned</th><th class="right">Action</th></tr></thead>
                <tbody>
                  {#each ipBans as entry (entry.ip)}
                    <tr>
                      <td><strong class="mono">{entry.ip}</strong></td>
                      <td class="reason">{entry.reason || 'No reason recorded'}</td>
                      <td class="date">{formatCreated(entry.created ?? null)}{#if entry.source}<span class="source">by {entry.source}</span>{/if}{#if entry.expires}<span class="source">expires {formatCreated(entry.expires)}</span>{/if}</td>
                      <td class="right">
                        <button class="btn small btn-danger" onclick={() => pardonIp(entry)} disabled={!canModerate || busy !== null} title={!canModerate ? 'Requires online server, Players and Commands permissions' : 'Pardon IP'}><History size={12} /> Pardon</button>
                      </td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
          {/if}
        {/if}
      </section>

      <p class="footer-note">Moderation commands are sent through Crafty's authorized console path and recorded in the Crafty audit log. Whitelist and IP ban changes use the same path and update whitelist.json, banned-players.json and banned-ips.json. Sessions, playtime and the activity calendar come from real Paper log join/leave lines retained in Mallard's bounded metrics store; ping is not available from Crafty's ping sample. Skins are loaded by the browser from the external mc-heads.net avatar service (no panel credentials are sent) with initials shown offline or if blocked.</p>
    {/if}
  </div>
</div>

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1060px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .dot-sep { margin: 0 6px; color: var(--faint); }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); margin-bottom: 22px; }
  .metric { display: grid; gap: 3px; padding: 12px 14px 12px 0; margin-right: 14px; border-right: 1px solid var(--border); min-width: 0; }
  .metric:last-child { border-right: none; margin-right: 0; padding-right: 0; }
  .label { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 11px; font-weight: 550; white-space: nowrap; }
  .value { font-size: 18px; line-height: 1.25; font-weight: 610; letter-spacing: -0.025em; white-space: nowrap; }
  .value.muted { color: var(--muted); font-size: 14px; font-weight: 540; }
  .sub { color: var(--faint); font-size: 10.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .section { padding-bottom: 24px; }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 13px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .section-head .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; white-space: normal; }
  .player-list { list-style: none; margin: 0; padding: 0; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); overflow: hidden; }
  .player-item { display: flex; align-items: center; gap: 11px; padding: 9px 12px; border-bottom: 1px solid var(--border); }
  .player-item:last-child { border-bottom: none; }
  .player-avatar { width: 30px; height: 30px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 7px; background: var(--surface-active); border: 1px solid var(--border-strong); color: var(--text-soft); font-size: 11px; font-weight: 650; overflow: hidden; }
  .player-avatar img { width: 100%; height: 100%; object-fit: cover; image-rendering: pixelated; display: block; }
  .player-avatar.tiny { width: 22px; height: 22px; font-size: 9px; border-radius: 5px; }
  .player-avatar.big { width: 48px; height: 48px; border-radius: 10px; font-size: 15px; }
  .player-item.selected { background: var(--surface-hover); }
  .session-meta { color: var(--muted); }
  .count-pill { padding: 1px 6px; border-radius: 999px; background: var(--surface-active); color: var(--muted); font-size: 10.5px; font-weight: 600; }
  .pill-danger { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 35%, transparent); background: var(--danger-soft); }
  .profiles-layout { display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 14px; align-items: start; }
  .profile-list { display: grid; gap: 5px; max-height: 520px; overflow-y: auto; }
  .profile-row { display: flex; align-items: center; gap: 8px; width: 100%; padding: 7px 8px; border: 1px solid var(--border); border-radius: 7px; background: var(--surface); text-align: left; color: var(--text-soft); }
  .profile-row:hover { background: var(--surface-hover); }
  .profile-row.active { border-color: var(--accent-border); background: var(--accent-soft); box-shadow: inset 0 0 0 1px var(--accent-border); }
  .profile-row-main { display: grid; gap: 1px; min-width: 0; }
  .profile-row-main strong { font-size: 12px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .profile-row-main small { color: var(--muted); font-size: 10px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .profile-detail { border: 1px solid var(--border); border-radius: 9px; background: var(--surface); padding: 12px 13px; display: grid; gap: 11px; min-width: 0; }
  .profile-head { display: flex; align-items: center; gap: 10px; }
  .profile-head > div { display: grid; gap: 3px; min-width: 0; }
  .profile-name-line { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
  .profile-name-line strong { font-size: 14px; font-weight: 630; }
  .profile-head small { color: var(--muted); font-size: 11px; }
  .profile-facts { margin: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px 14px; padding-top: 9px; border-top: 1px solid var(--border); }
  .profile-facts div { display: grid; gap: 2px; min-width: 0; }
  .profile-facts dt { color: var(--faint); font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; }
  .profile-facts dd { margin: 0; color: var(--text-soft); font-size: 11.5px; line-height: 1.4; overflow-wrap: anywhere; }
  .muted-dd { color: var(--muted) !important; }
  .activity-block { display: grid; gap: 5px; padding-top: 9px; border-top: 1px solid var(--border); }
  .activity-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .activity-head strong, .session-block > strong { font-size: 11.5px; font-weight: 600; color: var(--text-soft); }
  .activity-legend { display: inline-flex; align-items: center; gap: 3px; color: var(--faint); font-size: 9.5px; }
  .heat { display: inline-block; width: 14px; height: 14px; border-radius: 3px; border: 1px solid var(--border); }
  .activity-legend .heat { width: 10px; height: 10px; }
  .heat.lvl0 { background: var(--bg-elevated); }
  .heat.lvl1 { background: color-mix(in srgb, var(--accent) 28%, var(--bg-elevated)); }
  .heat.lvl2 { background: color-mix(in srgb, var(--accent) 48%, var(--bg-elevated)); }
  .heat.lvl3 { background: color-mix(in srgb, var(--accent) 70%, var(--bg-elevated)); }
  .heat.lvl4 { background: var(--accent); }
  .heatmap { display: grid; grid-template-columns: repeat(30, minmax(0, 1fr)); gap: 3px; max-width: 100%; }
  .heatmap .heat { width: 100%; aspect-ratio: 1; height: auto; min-width: 4px; }
  .activity-range { color: var(--faint); font-size: 9.5px; letter-spacing: 0.02em; }
  .session-block { display: grid; gap: 5px; padding-top: 9px; border-top: 1px solid var(--border); }
  .session-list { display: grid; gap: 4px; max-height: 190px; overflow-y: auto; }
  .session-row { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); }
  .session-dot { width: 7px; height: 7px; flex: none; border-radius: 50%; background: var(--faint); }
  .session-dot.live { background: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .session-times { flex: 1; min-width: 0; display: grid; gap: 1px; }
  .session-times strong { font-size: 11px; font-weight: 580; color: var(--text-soft); overflow-wrap: anywhere; }
  .session-times small { color: var(--faint); font-size: 10px; }
  .session-duration { color: var(--text-soft); font-size: 11px; white-space: nowrap; }
  .profile-empty { margin: 2px 0 0; color: var(--faint); font-size: 11px; line-height: 1.45; }
  .plan-note { display: flex; align-items: flex-start; gap: 5px; margin: 0 0 8px; color: var(--muted); font-size: 11px; line-height: 1.45; }
  .plan-note :global(svg) { flex: none; margin-top: 1px; }
  .plan-grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr); gap: 14px; }
  .plan-grid > div { min-width: 0; }
  .plan-grid h3 { margin: 0 0 6px; font-size: 11.5px; font-weight: 610; color: var(--text-soft); }
  .plan-table td, .plan-table th { padding: 6px 8px; font-size: 11px; }
  .plan-table .banned-name { gap: 6px; font-size: 11px; }
  .player-main { min-width: 0; flex: 1; display: grid; gap: 2px; }
  .player-name { font-size: 13px; font-weight: 600; }
  .player-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; color: var(--faint); font-size: 10.5px; }
  .online-pill { display: inline-flex; align-items: center; gap: 4px; color: var(--accent-bright); font-weight: 560; }
  .dot { width: 5px; height: 5px; border-radius: 50%; background: var(--accent); }
  .op-pill { display: inline-flex; align-items: center; gap: 3px; padding: 1px 5px; border-radius: 4px; background: var(--info-soft); color: var(--info); font-size: 9.5px; font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; }
  .player-actions { display: flex; align-items: center; gap: 5px; flex: none; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .action-locked { display: inline-flex; align-items: center; gap: 5px; color: var(--faint); font-size: 11px; }
  .empty { display: flex; align-items: flex-start; gap: 10px; padding: 17px 14px; border: 1px dashed var(--border-strong); border-radius: 8px; color: var(--muted); }
  .empty :global(svg) { flex: none; margin-top: 1px; }
  .empty strong { display: block; color: var(--text-soft); font-size: 12.5px; font-weight: 600; }
  .empty p { margin: 3px 0 0; font-size: 12px; line-height: 1.5; }
  .table-wrap { border: 1px solid var(--border); border-radius: 8px; overflow-x: auto; background: var(--surface); }
  .ban-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .ban-table th { text-align: left; padding: 8px 11px; color: var(--faint); font-size: 10.5px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; border-bottom: 1px solid var(--border); white-space: nowrap; }
  .ban-table th.right, .ban-table td.right { text-align: right; }
  .ban-table td { padding: 8px 11px; border-bottom: 1px solid var(--border); vertical-align: middle; }
  .ban-table tr:last-child td { border-bottom: none; }
  .banned-name { display: flex; align-items: center; gap: 8px; white-space: nowrap; }
  .reason { color: var(--muted); max-width: 300px; }
  .date { color: var(--muted); white-space: nowrap; }
  .source { display: block; color: var(--faint); font-size: 10.5px; }
  .note { display: flex; align-items: center; gap: 5px; margin: 8px 0 0; color: var(--warn); font-size: 11px; }
  .entry-toolbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
  .entry-toolbar-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; }
  .inline-form { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .inline-form input, .ip-form input { height: 30px; padding: 0 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); color: var(--text); font-size: 12px; outline: none; min-width: 0; }
  .inline-form input { width: 170px; }
  .inline-form input:focus, .ip-form input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .inline-form input:disabled, .ip-form input:disabled { opacity: 0.6; }
  .ip-form { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
  .ip-form input:first-child { width: 190px; }
  .ip-form input:nth-child(2) { flex: 1; min-width: 160px; }
  .entry-list { list-style: none; margin: 0; padding: 0; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); overflow: hidden; }
  .entry-row { display: flex; align-items: center; gap: 9px; padding: 7px 10px; border-bottom: 1px solid var(--border); }
  .entry-row:last-child { border-bottom: none; }
  .entry-main { flex: 1; min-width: 0; display: grid; gap: 1px; }
  .entry-main strong { font-size: 12.5px; font-weight: 600; color: var(--text-soft); }
  .entry-uuid { color: var(--faint); font-size: 10px; overflow-wrap: anywhere; }
  .footer-note { margin: 6px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  .state { margin: 36px auto; max-width: 420px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  @media (max-width: 800px) {
    .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .metric { border-bottom: 1px solid var(--border); }
    .metric:nth-child(2n) { border-right: none; margin-right: 0; }
    .metric:nth-child(n + 3) { border-bottom: none; }
    .player-item { flex-wrap: wrap; }
    .player-actions { width: 100%; padding-left: 41px; flex-wrap: wrap; }
    .profiles-layout { grid-template-columns: 1fr; }
    .profile-list { grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); max-height: 180px; }
    .profile-facts { grid-template-columns: 1fr; }
    .plan-grid { grid-template-columns: 1fr; }
  }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .section-head { flex-wrap: wrap; }
    .entry-toolbar { align-items: stretch; }
    .entry-toolbar-actions { width: 100%; }
    .entry-toolbar-actions .btn { flex: 1; justify-content: center; }
    .inline-form { width: 100%; }
    .inline-form input { flex: 1; width: auto; }
    .inline-form .btn { flex: none; }
    .ip-form input:first-child, .ip-form input:nth-child(2) { flex: 1 1 100%; width: auto; }
    .ip-form .btn { width: 100%; justify-content: center; }
  }
</style>
