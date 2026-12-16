<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    AlertTriangle,
    KeyRound,
    LoaderCircle,
    LockKeyhole,
    Pencil,
    Plus,
    Power,
    PowerOff,
    RefreshCw,
    Save,
    ShieldCheck,
    Trash2,
    UserPlus,
    Users,
    X
  } from '@lucide/svelte';
  import { api, apiV2, ApiError } from '../lib/api';
  import { toast, requestConfirm } from '../lib/ui.svelte';
  import { navigate } from '../lib/router.svelte';
  import type { AccessData, AccessRole, AccessUser, MeData } from '../lib/types';
  import { formatDateTime, initials } from '../lib/format';

  let { me }: { me: MeData } = $props();

  let data = $state<AccessData | null>(null);
  let loading = $state(true);
  let denied = $state(false);
  let error = $state('');
  let busy = $state<string | null>(null);

  let userModal = $state(false);
  let editingUserId = $state<string | null>(null);
  let userSaving = $state(false);
  let userError = $state('');
  let userForm = $state({ username: '', password: '', enabled: true, superuser: false, role_ids: [] as number[] });
  let usernameEl = $state<HTMLInputElement | null>(null);

  let roleModal = $state(false);
  let editingRoleId = $state<number | null>(null);
  let roleSaving = $state(false);
  let roleError = $state('');
  let roleNameEl = $state<HTMLInputElement | null>(null);
  let roleForm = $state({
    name: '',
    mfa_required: false,
    servers: {} as Record<string, { enabled: boolean; bits: boolean[] }>
  });

  const bits = $derived(data?.permission_bits ?? []);
  const bitLabels = ['Commands', 'Terminal', 'Logs', 'Schedule', 'Backup', 'Files', 'Config', 'Players'];
  const isSuperuser = $derived(data?.is_superuser ?? me.user.superuser);
  const canManageUsers = $derived(Boolean(data?.can_manage_users ?? isSuperuser));
  const canManageRoles = $derived(Boolean(data?.can_manage_roles ?? isSuperuser));

  function describeError(err: unknown): string {
    return err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Operation failed';
  }

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      data = await api<AccessData>('/access');
      denied = false;
      error = '';
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (!data && status === 403) denied = true;
      else if (!data) error = err instanceof Error ? err.message : 'Could not load access data';
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    load();
  });

  async function toggleUser(user: AccessUser) {
    if (busy || user.self || !canManageUsers) return;
    busy = `user-toggle:${user.id}`;
    try {
      await apiV2(`/users/${user.id}/`, { method: 'PATCH', body: JSON.stringify({ enabled: !user.enabled }) });
      toast(`${user.username} ${!user.enabled ? 'enabled' : 'disabled'}`, 'success');
      await load(true);
    } catch (err) {
      toast(describeError(err), 'error');
    } finally {
      busy = null;
    }
  }

  function removeUser(user: AccessUser) {
    if (busy || user.self || !canManageUsers) return;
    requestConfirm({
      title: `Delete ${user.username}?`,
      body: 'The account, its roles and its sessions/API keys are removed. This cannot be undone.',
      target: user.username,
      detail: `User #${user.id} · ${user.role_names.length ? user.role_names.join(', ') : 'No roles'}${user.superuser ? ' · Superuser' : ''}`,
      confirmLabel: 'Delete user',
      tone: 'danger',
      onConfirm: async () => {
        busy = `user-del:${user.id}`;
        try {
          await apiV2(`/users/${user.id}/`, { method: 'DELETE' });
          toast(`Deleted user ${user.username}`, 'success');
          await load(true);
        } finally {
          busy = null;
        }
      }
    });
  }

  async function openUserModal() {
    editingUserId = null;
    userForm = { username: '', password: '', enabled: true, superuser: false, role_ids: [] };
    userError = '';
    userModal = true;
    await tick();
    usernameEl?.focus();
  }

  async function openEditUserModal(user: AccessUser) {
    if (!canManageUsers || busy) return;
    editingUserId = user.id;
    userForm = {
      username: user.username,
      password: '',
      enabled: user.enabled,
      superuser: user.superuser,
      role_ids: [...user.role_ids]
    };
    userError = '';
    userModal = true;
    await tick();
    usernameEl?.focus();
  }

  function closeUserModal() {
    if (!userSaving) userModal = false;
  }

  function toggleUserRole(roleId: number) {
    if (userForm.role_ids.includes(roleId)) userForm.role_ids = userForm.role_ids.filter((r) => r !== roleId);
    else userForm.role_ids = [...userForm.role_ids, roleId];
  }

  async function saveUser(e: SubmitEvent) {
    e.preventDefault();
    if (userSaving) return;
    userError = '';
    const username = userForm.username.trim().toLowerCase();
    if (!/^[a-z0-9_]{3,20}$/.test(username)) {
      userError = 'Username must be 3-20 lowercase letters, numbers or underscores.';
      return;
    }
    const editing = editingUserId !== null;
    if (editing) {
      if (userForm.password && userForm.password.length < 8) {
        userError = 'Password must be at least 8 characters.';
        return;
      }
    } else if (userForm.password.length < 8) {
      userError = 'Password must be at least 8 characters.';
      return;
    }
    userSaving = true;
    try {
      if (editing && editingUserId) {
        const payload: Record<string, unknown> = {
          username,
          enabled: userForm.enabled,
          roles: userForm.role_ids
        };
        if (me.user.superuser) payload.superuser = userForm.superuser;
        if (userForm.password) payload.password = userForm.password;
        await apiV2(`/users/${editingUserId}/`, { method: 'PATCH', body: JSON.stringify(payload) });
        toast('User updated', 'success');
      } else {
        await apiV2('/users/', {
          method: 'POST',
          body: JSON.stringify({
            username,
            password: userForm.password,
            roles: userForm.role_ids,
            enabled: userForm.enabled,
            superuser: me.user.superuser ? userForm.superuser : false
          })
        });
        toast(`Created user ${username}`, 'success');
      }
      userModal = false;
      editingUserId = null;
      await load(true);
    } catch (err) {
      userError = describeError(err);
    } finally {
      userSaving = false;
    }
  }

  function maskBits(permissions: string): boolean[] {
    return Array.from({ length: 8 }, (_, i) => permissions[i] === '1');
  }

  async function openRoleModal(role?: AccessRole) {
    if (!canManageRoles) return;
    const servers: Record<string, { enabled: boolean; bits: boolean[] }> = {};
    for (const srv of data?.servers ?? []) {
      const existing = role?.servers.find((s) => s.server_id === srv.id);
      servers[srv.id] = existing
        ? { enabled: true, bits: maskBits(existing.permissions) }
        : { enabled: false, bits: Array(8).fill(false) };
    }
    editingRoleId = role?.id ?? null;
    roleForm = { name: role?.name ?? '', mfa_required: role?.mfa_required ?? false, servers };
    roleError = '';
    roleModal = true;
    await tick();
    roleNameEl?.focus();
  }

  function closeRoleModal() {
    if (!roleSaving) roleModal = false;
  }

  async function saveRole(e: SubmitEvent) {
    e.preventDefault();
    if (roleSaving) return;
    roleError = '';
    const name = roleForm.name.trim();
    if (!name) {
      roleError = 'Role name is required.';
      return;
    }
    if (/[,\[\]]/.test(name)) {
      roleError = 'Role name cannot contain commas or brackets.';
      return;
    }
    const servers = (data?.servers ?? [])
      .filter((srv) => roleForm.servers[srv.id]?.enabled)
      .map((srv) => ({
        server_id: srv.id,
        permissions: roleForm.servers[srv.id].bits.map((b) => (b ? '1' : '0')).join('')
      }));
    const payload: Record<string, unknown> = { name, servers, mfa_required: roleForm.mfa_required };
    roleSaving = true;
    try {
      if (editingRoleId === null) {
        if (me.user.superuser) payload.manager = null;
        await apiV2('/roles/', { method: 'POST', body: JSON.stringify(payload) });
        toast('Role created', 'success');
      } else {
        await apiV2(`/roles/${editingRoleId}/`, { method: 'PATCH', body: JSON.stringify(payload) });
        toast('Role updated', 'success');
      }
      roleModal = false;
      await load(true);
    } catch (err) {
      roleError = describeError(err);
    } finally {
      roleSaving = false;
    }
  }

  function removeRole(role: AccessRole) {
    if (busy || !canManageRoles) return;
    requestConfirm({
      title: `Delete role ${role.name}?`,
      body: 'The role is removed from every user and server. Users keep their accounts but lose permissions granted only by this role.',
      target: role.name,
      detail: `Role #${role.id} · ${role.servers.length} server${role.servers.length === 1 ? '' : 's'}`,
      confirmLabel: 'Delete role',
      tone: 'danger',
      onConfirm: async () => {
        busy = `role-del:${role.id}`;
        try {
          await apiV2(`/roles/${role.id}/`, { method: 'DELETE' });
          toast(`Deleted role ${role.name}`, 'success');
          await load(true);
        } finally {
          busy = null;
        }
      }
    });
  }

  function rolePermissions(role: AccessRole): string[] {
    const out: string[] = [];
    for (const srv of role.servers) {
      const labels = bitLabels.filter((_, i) => srv.permissions[i] === '1');
      out.push(`${srv.server_name}: ${labels.length ? labels.join(', ') : 'no permissions'}`);
    }
    return out;
  }
</script>

<svelte:head><title>Users &amp; roles · Mallard</title></svelte:head>

<div class="page-scroll scroll-thin">
  <div class="page">
    <header class="page-head">
      <div>
        <div class="title-line">
          <h1>Users &amp; roles</h1>
          <span class="pill">{isSuperuser ? 'Superuser administration' : 'Delegated administration'}</span>
        </div>
        <p class="head-sub">Accounts and per-server roles · actions use Crafty's validated users/roles API; passwords are never displayed or logged</p>
      </div>
      <div class="head-actions">
        <button class="icon-btn" onclick={() => load(true)} aria-label="Refresh access data" title="Refresh"><RefreshCw size={15} class={loading ? 'spin' : ''} /></button>
        <button class="btn" onclick={() => navigate('/mallard/settings')}>Back to Settings</button>
      </div>
    </header>

    {#if denied}
      <div class="state"><LockKeyhole size={22} /><h2>Superuser access required</h2><p>User and role management requires a superuser account or delegated user/role configuration permission.</p></div>
    {:else if error && !data}
      <div class="state"><AlertTriangle size={22} /><h2>Could not load users and roles</h2><p>{error}</p><button class="btn" onclick={() => load()}>Try again</button></div>
    {:else if loading && !data}
      <div class="loading"><LoaderCircle size={17} class="spin" /> Loading access data…</div>
    {:else if data}
      {#if canManageUsers || isSuperuser}
        <section class="section">
          <div class="section-head">
            <div>
              <h2><Users size={15} /> Users <span class="count-pill">{data.users.length}</span></h2>
              <p class="sub">Roles grant server access; superusers have every permission on every server.</p>
            </div>
            {#if canManageUsers}
              <button class="btn btn-primary" onclick={openUserModal}><UserPlus size={13} /> Add user</button>
            {/if}
          </div>
          <div class="user-list">
            {#each data.users as user (user.id)}
              <article class="user-row" class:disabled={!user.enabled}>
                <span class="avatar">{initials(user.username)}</span>
                <div class="user-main">
                  <div class="user-title">
                    <strong>{user.username}</strong>
                    {#if user.self}<span class="pill pill-info">You</span>{/if}
                    {#if user.superuser}<span class="pill pill-ok"><ShieldCheck size={11} /> Superuser</span>{/if}
                    <span class="pill" class:pill-ok={user.enabled} class:pill-warn={!user.enabled}>{user.enabled ? 'Enabled' : 'Disabled'}</span>
                  </div>
                  <div class="user-meta">
                    <span>User #{user.id}</span>
                    <span class="sep">·</span>
                    <span>Created {formatDateTime(user.created)}</span>
                    <span class="sep">·</span>
                    <span>{user.role_names.length ? user.role_names.join(', ') : 'No roles'}</span>
                  </div>
                </div>
                {#if canManageUsers}
                  <div class="row-actions">
                    <button class="btn small" onclick={() => openEditUserModal(user)} disabled={busy !== null}><Pencil size={12} /> Edit</button>
                    <button class="btn small" onclick={() => toggleUser(user)} disabled={user.self || busy !== null} title={user.self ? 'You cannot disable your own account' : user.enabled ? 'Disable account' : 'Enable account'}>
                      {#if user.enabled}<PowerOff size={12} /> Disable{:else}<Power size={12} /> Enable{/if}
                    </button>
                    <button class="btn small btn-danger" onclick={() => removeUser(user)} disabled={user.self || busy !== null} title={user.self ? 'You cannot delete your own account here' : 'Delete user'}><Trash2 size={12} /> Delete</button>
                  </div>
                {/if}
              </article>
            {/each}
          </div>
        </section>
      {/if}

      {#if canManageRoles || isSuperuser}
        <section class="section">
          <div class="section-head">
            <div>
              <h2><KeyRound size={15} /> Roles <span class="count-pill">{data.roles.length}</span></h2>
              <p class="sub">Each role maps servers to the 8 per-server permissions enforced by the backend.</p>
            </div>
            {#if canManageRoles}
              <button class="btn btn-primary" onclick={() => openRoleModal()}><Plus size={13} /> Add role</button>
            {/if}
          </div>
          <div class="role-list">
            {#each data.roles as role (role.id)}
              <article class="role-card">
                <div class="role-main">
                  <div class="role-title">
                    <strong>{role.name}</strong>
                    <span class="pill">Role #{role.id}</span>
                    {#if role.mfa_required}<span class="pill pill-warn">MFA required</span>{/if}
                  </div>
                  {#if role.servers.length === 0}
                    <p class="role-empty">No servers assigned to this role.</p>
                  {:else}
                    <ul class="perm-lines">
                      {#each rolePermissions(role) as line (line)}
                        <li><span class="perm-dot"></span><span>{line}</span></li>
                      {/each}
                    </ul>
                  {/if}
                </div>
                {#if canManageRoles}
                  <div class="row-actions">
                    <button class="btn small" onclick={() => openRoleModal(role)} disabled={busy !== null}><Pencil size={12} /> Edit</button>
                    <button class="btn small btn-danger" onclick={() => removeRole(role)} disabled={busy !== null}><Trash2 size={12} /> Delete</button>
                  </div>
                {/if}
              </article>
            {/each}
          </div>
        </section>
      {/if}
      <p class="footer-note">Users sign in at <code>/mallard/login</code> with the password set here. Self-service MFA, passkeys and API keys are under <button class="inline-link" onclick={() => navigate('/mallard/settings/security')}>Security</button>.</p>
    {/if}
  </div>
</div>

{#if userModal}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closeUserModal(); }}>
    <div class="modal animate-pop" role="dialog" aria-modal="true" aria-labelledby="user-modal-title">
      <div class="modal-head">
        <div>
          <h2 id="user-modal-title">{editingUserId ? 'Edit user' : 'Add user'}</h2>
          <p>{editingUserId ? 'Update account details, roles or reset the password' : 'Creates a local account and assigns roles'}</p>
        </div>
        <button class="icon-btn" onclick={closeUserModal} disabled={userSaving} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body" onsubmit={saveUser} novalidate>
        <label class="field"><span>Username</span><input bind:this={usernameEl} type="text" class="mono" maxlength="20" bind:value={userForm.username} placeholder="friend_name" disabled={userSaving} autocapitalize="none" spellcheck="false" /></label>
        <label class="field">
          <span>{editingUserId ? 'New password' : 'Password'}</span>
          <input type="password" bind:value={userForm.password} minlength="8" placeholder={editingUserId ? 'Leave blank to keep current password' : 'At least 8 characters'} disabled={userSaving} autocomplete="new-password" />
          <small>{editingUserId ? 'Leave blank to keep the current password. Minimum 8 characters when changing.' : 'Minimum 8 characters. Share it securely; it is hashed by the backend and never shown again.'}</small>
        </label>
        <div class="field">
          <span>Roles</span>
          {#if data?.roles.length === 0}<small>No roles exist yet — create a role first or make a superuser.</small>{/if}
          <div class="role-checks">
            {#each data?.roles ?? [] as role (role.id)}
              <label class="check-card">
                <input type="checkbox" checked={userForm.role_ids.includes(role.id)} onchange={() => toggleUserRole(role.id)} disabled={userSaving} />
                <span><strong>{role.name}</strong><small>{role.servers.length} server{role.servers.length === 1 ? '' : 's'}</small></span>
              </label>
            {/each}
          </div>
        </div>
        <div class="check-row"><input type="checkbox" bind:checked={userForm.enabled} disabled={userSaving} /><span><strong>Enabled</strong><small>Allow sign-in immediately.</small></span></div>
        {#if me.user.superuser}
          <div class="check-row"><input type="checkbox" bind:checked={userForm.superuser} disabled={userSaving} /><span><strong>Superuser</strong><small>Full authority over every server and panel setting. Use sparingly.</small></span></div>
        {/if}
        {#if userError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{userError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeUserModal} disabled={userSaving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={userSaving}>
            {#if userSaving}<LoaderCircle size={13} class="spin" /> {editingUserId ? 'Saving…' : 'Creating…'}{:else if editingUserId}<Save size={13} /> Save changes{:else}<UserPlus size={13} /> Create user{/if}
          </button>
        </div>
      </form>
    </div>
  </div>
{/if}

{#if roleModal && data}
  <div class="modal-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) closeRoleModal(); }}>
    <div class="modal wide animate-pop" role="dialog" aria-modal="true" aria-labelledby="role-modal-title">
      <div class="modal-head">
        <div><h2 id="role-modal-title">{editingRoleId === null ? 'Add role' : 'Edit role'}</h2><p>Choose servers and their permission bits</p></div>
        <button class="icon-btn" onclick={closeRoleModal} disabled={roleSaving} aria-label="Close"><X size={16} /></button>
      </div>
      <form class="modal-body scroll-thin" onsubmit={saveRole} novalidate>
        <label class="field"><span>Role name</span><input bind:this={roleNameEl} type="text" maxlength="64" bind:value={roleForm.name} placeholder="Moderator" disabled={roleSaving} /></label>
        <div class="check-row"><input type="checkbox" bind:checked={roleForm.mfa_required} disabled={roleSaving} /><span><strong>Require MFA</strong><small>Members must sign in with MFA when configured on their account.</small></span></div>
        <div class="field">
          <span>Server permissions</span>
          <div class="server-perms">
            {#each data.servers as srv (srv.id)}
              {@const cfg = roleForm.servers[srv.id]}
              <div class="server-perm-card" class:enabled={cfg?.enabled}>
                <label class="server-toggle">
                  <input type="checkbox" checked={cfg?.enabled ?? false} onchange={() => { if (roleForm.servers[srv.id]) roleForm.servers[srv.id].enabled = !roleForm.servers[srv.id].enabled; }} disabled={roleSaving} />
                  <span><strong>{srv.name}</strong><small class="mono">{srv.id}</small></span>
                </label>
                {#if cfg?.enabled}
                  <div class="bit-grid">
                    {#each bits as bit (bit.index)}
                      <label class="bit-check">
                        <input type="checkbox" checked={cfg.bits[bit.index]} onchange={() => { cfg.bits[bit.index] = !cfg.bits[bit.index]; }} disabled={roleSaving} />
                        <span>{bit.label}</span>
                      </label>
                    {/each}
                  </div>
                {/if}
              </div>
            {/each}
          </div>
        </div>
        {#if roleError}<div class="form-error" role="alert"><AlertTriangle size={13} /><span>{roleError}</span></div>{/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeRoleModal} disabled={roleSaving}>Cancel</button>
          <button type="submit" class="btn btn-primary" disabled={roleSaving}>{#if roleSaving}<LoaderCircle size={13} class="spin" /> Saving…{:else}<Save size={13} /> {editingRoleId === null ? 'Create role' : 'Save changes'}{/if}</button>
        </div>
      </form>
    </div>
  </div>
{/if}

<style>
  .page-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; }
  .page { max-width: 1080px; margin: 0 auto; padding: 22px 26px 40px; }
  .page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 16px; }
  .title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0 4px 0 0; font-size: 21px; line-height: 1.2; font-weight: 630; letter-spacing: -0.03em; }
  .head-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
  .head-actions { display: flex; align-items: center; gap: 7px; flex: none; }
  .section { padding-bottom: 22px; margin-bottom: 20px; border-bottom: 1px solid var(--border); }
  .section:last-of-type { border-bottom: none; }
  .section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
  h2 { display: flex; align-items: center; gap: 7px; margin: 0; font-size: 14px; font-weight: 620; letter-spacing: -0.01em; }
  h2 :global(svg) { color: var(--muted); }
  .count-pill { padding: 1px 6px; border-radius: 999px; background: var(--surface-active); color: var(--muted); font-size: 10.5px; font-weight: 600; }
  .sub { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; }
  .user-list, .role-list { display: grid; gap: 8px; }
  .user-row, .role-card { display: flex; align-items: flex-start; gap: 10px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 9px; background: var(--surface); }
  .user-row.disabled { opacity: 0.7; }
  .avatar { width: 30px; height: 30px; flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 7px; background: var(--surface-active); border: 1px solid var(--border-strong); color: var(--text-soft); font-size: 11px; font-weight: 650; }
  .user-main, .role-main { flex: 1; min-width: 0; display: grid; gap: 4px; }
  .user-title, .role-title { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
  .user-title strong, .role-title strong { font-size: 13px; font-weight: 620; margin-right: 2px; }
  .user-meta { display: flex; flex-wrap: wrap; gap: 5px; color: var(--muted); font-size: 11.5px; }
  .sep { color: var(--faint); }
  .row-actions { display: flex; align-items: center; gap: 5px; flex: none; }
  .btn.small { height: 27px; padding: 0 8px; font-size: 11.5px; }
  .perm-lines { list-style: none; margin: 2px 0 0; padding: 0; display: grid; gap: 3px; font-size: 11.5px; color: var(--muted); }
  .perm-lines li { display: flex; align-items: flex-start; gap: 6px; }
  .perm-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--accent); margin-top: 5px; flex: none; }
  .role-empty { margin: 2px 0 0; color: var(--faint); font-size: 11.5px; }
  .footer-note { margin: 6px 0 0; padding-top: 12px; border-top: 1px solid var(--border); color: var(--faint); font-size: 11px; line-height: 1.5; }
  .footer-note code { font-family: var(--font-mono); color: var(--muted); }
  .footer-note .inline-link { border: none; background: transparent; padding: 0; color: var(--accent-bright); font: inherit; text-decoration: underline; text-underline-offset: 2px; }
  .state { margin: 44px auto; max-width: 440px; display: grid; justify-items: center; text-align: center; gap: 7px; color: var(--muted); }
  .state h2 { font-size: 16px; margin-top: 4px; }
  .state p { margin: 0 0 8px; font-size: 13px; line-height: 1.55; }
  .loading { display: flex; align-items: center; gap: 8px; padding: 36px 0; color: var(--muted); font-size: 13px; }
  .modal-overlay { position: fixed; inset: 0; z-index: 110; display: flex; align-items: flex-start; justify-content: center; padding: 6vh 16px 16px; background: rgba(2, 6, 5, 0.6); backdrop-filter: blur(4px); overflow-y: auto; }
  .modal { width: min(540px, 100%); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 11px; box-shadow: var(--shadow); overflow: hidden; }
  .modal.wide { width: min(660px, 100%); }
  .modal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--border); }
  .modal-head h2 { margin: 0; font-size: 15px; font-weight: 630; }
  .modal-head p { margin: 2px 0 0; color: var(--muted); font-size: 11.5px; }
  .modal-body { padding: 14px 16px 16px; display: grid; gap: 12px; max-height: calc(90vh - 70px); overflow-y: auto; }
  .field { display: grid; gap: 5px; font-size: 12px; font-weight: 560; color: var(--text-soft); }
  .field input { width: 100%; height: 34px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: 6px; color: var(--text); padding: 0 9px; font-size: 12.5px; outline: none; }
  .field input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .field small { color: var(--faint); font-size: 10.5px; font-weight: 450; line-height: 1.4; }
  .check-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; color: var(--text-soft); }
  .check-row input { margin-top: 2px; accent-color: var(--accent); }
  .check-row span { display: grid; gap: 1px; }
  .check-row strong { font-weight: 570; }
  .check-row small { color: var(--faint); font-size: 10.5px; }
  .role-checks { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
  .check-card { display: flex; align-items: flex-start; gap: 7px; padding: 7px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-elevated); font-weight: 450; }
  .check-card input { width: auto; height: auto; margin-top: 2px; accent-color: var(--accent); }
  .check-card span { display: grid; gap: 1px; }
  .check-card strong { font-size: 11.5px; font-weight: 560; color: var(--text-soft); }
  .check-card small { font-size: 10px; color: var(--faint); }
  .server-perms { display: grid; gap: 8px; }
  .server-perm-card { border: 1px solid var(--border); border-radius: 8px; background: var(--bg-elevated); padding: 8px 10px; }
  .server-perm-card.enabled { border-color: var(--accent-border); background: var(--surface); }
  .server-toggle { display: flex; align-items: flex-start; gap: 8px; font-weight: 450; }
  .server-toggle input { width: auto; height: auto; margin-top: 2px; accent-color: var(--accent); }
  .server-toggle span { display: grid; gap: 1px; }
  .server-toggle strong { font-size: 12.5px; font-weight: 600; color: var(--text); }
  .server-toggle small { font-size: 10px; color: var(--faint); }
  .bit-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin-top: 9px; padding-top: 9px; border-top: 1px solid var(--border); }
  .bit-check { display: flex; align-items: center; gap: 5px; font-size: 11px; font-weight: 480; color: var(--muted); }
  .bit-check input { width: auto; height: auto; accent-color: var(--accent); }
  .form-error { display: flex; align-items: flex-start; gap: 6px; padding: 8px 9px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: 6px; background: var(--danger-soft); color: var(--danger); font-size: 12px; line-height: 1.4; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; padding-top: 4px; }
  @media (max-width: 760px) {
    .page { padding: 16px 14px 32px; }
    .page-head, .section-head { flex-direction: column; gap: 10px; }
    .user-row, .role-card { flex-wrap: wrap; }
    .row-actions { width: 100%; padding-left: 40px; }
    .role-checks, .bit-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .modal-overlay { padding: 10px; }
  }
</style>
