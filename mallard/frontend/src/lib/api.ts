export class ApiError extends Error {
  status: number;
  code: string;
  data: unknown;

  constructor(status: number, code: string, message: string, data?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

interface ApiEnvelope<T> {
  status: string;
  data?: T;
  error?: string;
  error_data?: string;
  cooldown_time?: string;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/v3/mallard${path}`, {
      credentials: 'same-origin',
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(init.headers ?? {})
      }
    });
  } catch (err) {
    throw new ApiError(0, 'NETWORK_ERROR', err instanceof Error ? err.message : 'Network error');
  }
  let json: ApiEnvelope<T> | null = null;
  try {
    json = (await res.json()) as ApiEnvelope<T>;
  } catch {
    throw new ApiError(res.status, 'INVALID_RESPONSE', 'The server returned an unreadable response');
  }
  if (!res.ok || json.status === 'error') {
    const code = json.error ?? 'HTTP_ERROR';
    if (res.status === 401 || code === 'ACCESS_DENIED' || code === 'INVALID_TOKEN') {
      window.dispatchEvent(new CustomEvent('mallard-unauthorized', { detail: code }));
    }
    throw new ApiError(res.status, code, json.error_data ?? json.error ?? 'Request failed', json);
  }
  return json.data as T;
}

export async function apiV2<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/v2${path}`, {
      credentials: 'same-origin',
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(init.headers ?? {})
      }
    });
  } catch (err) {
    throw new ApiError(0, 'NETWORK_ERROR', err instanceof Error ? err.message : 'Network error');
  }
  let json: { status?: string; data?: T; error?: string; error_data?: string } | null = null;
  try {
    json = await res.json();
  } catch {
    throw new ApiError(res.status, 'INVALID_RESPONSE', 'The server returned an unreadable response');
  }
  if (!res.ok || json?.status === 'error') {
    const code = json?.error ?? 'HTTP_ERROR';
    if (res.status === 401 || code === 'ACCESS_DENIED') {
      window.dispatchEvent(new CustomEvent('mallard-unauthorized', { detail: code }));
    }
    throw new ApiError(res.status, code, json?.error_data ?? json?.error ?? 'Request failed', json);
  }
  return json?.data as T;
}

export async function login(username: string, password: string, totp?: string, backupCode?: string): Promise<void> {
  const body: Record<string, string> = { username, password };
  if (totp) body.totp = totp;
  if (backupCode) body.backup_code = backupCode;
  let res: Response;
  try {
    res = await fetch('/api/v2/auth/login/', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', 'Cannot reach the Mallard backend');
  }
  const json = (await res.json().catch(() => null)) as ApiEnvelope<unknown> | null;
  if (!res.ok || !json || json.status !== 'ok') {
    throw new ApiError(
      res.status,
      json?.error ?? 'LOGIN_FAILED',
      json?.error_data ?? 'Sign-in failed',
      json
    );
  }
}

export async function logout(): Promise<void> {
  try {
    await api('/logout', { method: 'POST' });
  } catch {
    // clearing the client state is enough to show the sign-in screen again
  }
}
