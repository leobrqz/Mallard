<script lang="ts">
  import { onMount } from 'svelte';
  import {
    AlertTriangle,
    Ban,
    CircleOff,
    Clock3,
    History,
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
  import type { PlayersData, ServerRow } from '../lib/types';
  import { formatDateTime, initials, relativeTime } from '../lib/format';

  let {
    server,
    serverId,
    onRefresh
  }: {
    server: ServerRow | null;
    serverId: string;
    onRefresh: () => Promise<void> | void;
  } = $props();

  let data = $state<PlayersData | null>(null);
  let loading = $state(true);
  let error = $state('');
  let busy = $state<string | null>(null);
  let pollTimer: number | null = null;

  const displayName = $derived(data?.server.name ?? server?.name ?? 'Server');
  const perms = $derived(data?.permissions ?? server?.permissions ?? null);
  const running = $derived(Boolean(data?.stats.running));
  const canModerate = $derived(Boolean(perms?.players && perms?.commands && running));

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<PlayersData>(`/servers/${serverId}/players`);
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
    load();
  });

  function onServerChanged(e: Event) {
    if ((e as CustomEvent<string>).detail === serverId) setTimeout(() => load(true), 900);
  }

  onMount(() => {
    pollTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, 7000);
    window.addEventListener('mallard-server-changed', onServerChanged);
    return () => {
      if (pollTimer) window.clearInterval(pollTimer);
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
          <span class="label"><Clock3 size={12} /> Session history</span>
          <span class="value muted">Not collected</span>
          <span class="sub">Playtime arrives with retention store</span>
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
              <li class="player-item">
                <span class="player-avatar">{initials(player.name)}</span>
                <span class="player-main">
                  <span class="player-name">{player.name}</span>
                  <span class="player-meta">
                    <span class="online-pill"><span class="dot"></span> Online</span>
                    {#if op}<span class="op-pill"><Shield size={10} /> Operator</span>{/if}
                    {#if player.id}<span class="mono">{player.id}</span>{/if}
                  </span>
                </span>
                <span class="player-actions">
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

      <p class="footer-note">Moderation commands are sent through Crafty's authorized console path and recorded in the Crafty audit log. Session history, playtime, skins and individual player profiles are scheduled for the next stage.</p>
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
  .player-avatar { width: 30px; height: 30px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 7px; background: var(--surface-active); border: 1px solid var(--border-strong); color: var(--text-soft); font-size: 11px; font-weight: 650; }
  .player-avatar.tiny { width: 22px; height: 22px; font-size: 9px; border-radius: 5px; }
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
  }
  @media (max-width: 680px) {
    .page { padding: 16px 14px 32px; }
    .page-head { flex-direction: column; gap: 10px; }
    .section-head { flex-wrap: wrap; }
  }
</style>
